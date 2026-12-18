# SPDX-License-Identifier: GPL-2.0-or-later
"""What the chat asks the user before a tool runs, and what it remembers."""
from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from unittest import mock

from qgis.PyQt.QtCore import QCoreApplication
from qgis.PyQt.QtWidgets import QLabel, QPushButton

from ._support import load, start_qgis

approval = load("core.approval")
profiles = load("core.profiles")
reg = load("core.tool_registry")
se = load("core.session")
widgets = load("ui.chat_widgets")

OUTSIDE = os.path.join(tempfile.gettempdir(), "elsewhere", "a.gpkg")
TEXT = {"type": "string"}
RENAME, DELETE = ("files", {"action": "rename"}), ("files", {"action": "delete"})
UNSAVED = ("files", {"action": "rename", "path": "unsaved"})  # `files` says that this path would lose work
LOST = ("12 features would be lost",)


class _Settings:
    """In-memory settings: never touches the user's QGIS profile."""

    def __init__(self, mode):
        self.permission_mode, self.effort_level, self.custom_instructions = mode, "medium", ""

    def get(self, _key, default=""):
        return default

    def set(self, _key, _value):
        pass

    def active_profile(self):
        return profiles.ProviderProfile(id="t", name="t", provider_kind="local", base_url="http://127.0.0.1:9/v1", model="m")

    def ready_profile(self):
        return self.active_profile()


@unittest.skipIf(start_qgis() is None, "needs a headless QGIS (python-qgis)")
class ChatTestCase(unittest.TestCase):
    """A chat with two tools: `files` (action rename or delete) and `add_data` (uri)."""

    def setUp(self):
        self.ran, self.asked, self.shown, self.offered, self.payloads = [], [], [], [], []
        self.sent = []  # the messages of every request to the model
        self.registry = reg.ToolRegistry()
        files = {"action": {"type": "string", "enum": ["rename", "delete"]}, "path": TEXT}
        self.registry.register(reg.ToolSpec(
            name="files", description="d", danger="write", handler=self.run_tool,
            parameters={"type": "object", "properties": files, "required": ["action"]},
            dynamic_danger=lambda a: "destructive" if a["action"] == "delete" else "write",
            precheck=lambda a: reg.tool_error("No such file.", code="FILE_NOT_FOUND") if a.get("path") == "missing" else None,
            notices=lambda a: [approval.Notice(LOST[0])] if a.get("path") == "unsaved" else []))
        self.registry.register(reg.ToolSpec(name="add_data", description="d", danger="write", handler=self.run_tool,
                                            parameters={"type": "object", "properties": {"uri": TEXT}}))

    def run_tool(self, args):
        self.ran.append(args)
        if args.get("path") == "roads":  # a handler that finds two layers called roads
            raise reg.AmbiguousLayerError("roads", [{"id": "roads_a"}, {"id": "roads_b"}])
        return {"status": "done"}

    def chat(self, *calls, mode="careful", answers=()):
        """Plays a model that makes these (tool, arguments) calls in turn; returns "done" or the error code of each call."""
        session = se.QCopilotSession(settings=_Settings(mode), registry=self.registry, context_provider=dict,
                                     on_before_first_write=lambda *_a: None)
        self.addCleanup(session.shutdown)
        self.session = session
        # a call is (tool, arguments), or a list of them that the model sends in one message
        replies = [{"role": "assistant", "content": "", "tool_calls": [
            {"id": f"c{i}-{j}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}
            for j, (name, args) in enumerate(call if isinstance(call, list) else [call])]}
            for i, call in enumerate(calls)]
        answers, results, finished = iter(answers), [], []

        def stream(_run, _profile, messages, tools, *_rest):
            self.offered.append({t["function"]["name"] for t in tools})
            self.sent.append(json.loads(json.dumps(messages, default=str)))
            return {"assistant_message": replies.pop(0) if replies else {"role": "assistant", "content": "Done."}}

        def user(_run, tc_id, _tool, args, question):
            self.asked.append(question)
            self.shown.append(args)
            answer = next(answers, "allow_once")
            if answer == "stop":  # the user clicks Stop while the question is open
                session.cancel_run()
            else:
                session.submit_approval(tc_id, answer)

        session.approval_needed.connect(user)
        session.question_needed.connect(lambda _run, tc_id, _args: session.submit_question_answer(tc_id, "stop"))
        session.tool_finished.connect(lambda _run, _tc, _tool, result: results.append(result.get("code") or result.get("status")))
        session.tool_finished.connect(lambda _run, _tc, _tool, result: self.payloads.append(result))
        session.run_completed.connect(lambda *a: finished.append(a))
        with mock.patch.object(session, "_stream_completion", side_effect=stream):
            session.send_message("Load the data")
            end = time.monotonic() + 20
            while not finished and time.monotonic() < end:
                QCoreApplication.processEvents()
                time.sleep(0.01)
        self.assertTrue(finished, "the run did not finish")
        self.status = finished[0][1]
        return results


class FlowTests(ChatTestCase):
    def test_wrong_arguments_are_refused_before_anybody_is_asked(self):
        codes = self.chat(("files", {"action": "rename", "file": "a"}), ("files", {"action": "copy"}), ("files", {"path": "a"}))
        self.assertEqual((codes, self.asked, self.ran), (["BAD_ARGUMENT"] * 3, [], []))

    def test_one_tool_name_instead_of_a_list_is_understood(self):
        self.chat(("enable_qgis_tools", {"tool_names": "files"}))
        self.assertNotIn("files", self.offered[0])
        self.assertIn("files", self.offered[1])

    def test_internal_arguments_and_the_label_of_the_model_are_dropped(self):
        self.chat(("files", {"action": "rename", "step_label": "Reading the parcel table", "_prefetched": {"x": 1}, "_out_dir": "C:/"}))
        self.assertEqual((self.shown, self.ran), ([{"action": "rename"}], [{"action": "rename"}]))

    def test_a_call_that_cannot_work_is_refused_before_anybody_is_asked(self):
        self.assertEqual(self.chat(("files", {"action": "delete", "path": "missing"})), ["FILE_NOT_FOUND"])
        self.assertEqual((self.asked, self.ran), ([], []))

    def test_allow_for_session_covers_one_action(self):
        self.assertEqual(self.chat(RENAME, RENAME, DELETE, DELETE, answers=["allow_session"]), ["done"] * 4)
        self.assertEqual([q.danger for q in self.asked], ["write", "destructive", "destructive"])

    def test_lost_work_is_asked_in_autopilot_and_after_allow_for_session(self):
        self.chat(RENAME, UNSAVED, answers=["allow_session"])
        self.assertEqual(self.chat(UNSAVED, DELETE, mode="autopilot", answers=["deny"]), ["USER_DENIED", "done"])
        self.assertEqual([q.notices for q in self.asked], [(), LOST, LOST])

    def test_ask_mode_is_read_only(self):
        self.assertEqual(self.chat(RENAME, mode="ask"), ["READ_ONLY_MODE"])
        self.assertEqual((self.asked, self.ran), ([], []))


class PreflightTests(ChatTestCase):
    """The spatial check before a call: its errors and warnings reach the model, and a broken check stops the call."""

    def test_a_preflight_that_fails_refuses_the_call(self):
        with mock.patch.object(se, "preflight_check_tool_call", side_effect=RuntimeError("CRS lookup broke")):
            self.assertEqual(self.chat(RENAME, mode="autopilot"), ["PREFLIGHT_FAILED"])
        self.assertIn("CRS lookup broke", self.payloads[0]["_error"])
        self.assertEqual((self.asked, self.ran), ([], []))

    def test_a_layer_name_that_two_layers_have_is_refused_before_anybody_is_asked(self):
        ambiguous = reg.AmbiguousLayerError("roads", [{"id": "roads_a"}, {"id": "roads_b"}])
        with mock.patch.object(se, "preflight_check_tool_call", side_effect=ambiguous):
            self.assertEqual(self.chat(RENAME), ["AMBIGUOUS_LAYER"])
        self.assertEqual(self.payloads[0]["facts"]["layers"], [{"id": "roads_a"}, {"id": "roads_b"}])
        self.assertEqual((self.asked, self.ran), ([], []))

    def test_a_tool_that_finds_two_layers_returns_their_ids(self):
        self.assertEqual(self.chat(("files", {"action": "rename", "path": "roads"}), mode="autopilot"), ["AMBIGUOUS_LAYER"])
        self.assertIn("roads_b", json.dumps(self.payloads[0]))

    def test_the_area_and_folder_of_an_osm_download_are_found_on_the_main_thread(self):
        self.registry.register(reg.ToolSpec(name="fetch_osm_overpass", description="d", danger="read", handler=self.run_tool,
                                            parameters={"type": "object", "properties": {"tag_key": TEXT}}))

        def resolve(args, _settings=None):
            args["_bbox"] = [106.8, -6.3, 106.9, -6.2]

        with mock.patch.object(load("tools.open_datasets"), "resolve_open_dataset_on_main", side_effect=resolve) as called:
            self.assertEqual(self.chat(("fetch_osm_overpass", {"tag_key": "amenity"}), mode="autopilot"), ["done"])
        self.assertEqual(called.call_count, 1)
        self.assertEqual(self.ran[0]["_bbox"], [106.8, -6.3, 106.9, -6.2])

    def open_data_chat(self, args):
        """A chat that loads open data with the real area and folder lookup; returns what the download step was given."""
        props = {"source": TEXT, "layer": TEXT, "output_folder": TEXT, "bbox_wgs84": {"type": "array", "items": {"type": "number"}}}
        self.registry.register(reg.ToolSpec(name="load_open_dataset", description="d", danger="write", handler=self.run_tool,
                                            parameters={"type": "object", "properties": props, "required": ["source"]}))
        downloads = []
        with mock.patch.object(se.QCopilotSession, "_prefetch_tool_in_worker",
                               side_effect=lambda _name, a, _net: downloads.append(dict(a))):
            codes = self.chat(("load_open_dataset", args), mode="careful")
        return codes, downloads

    def test_the_area_of_a_layer_reaches_the_download(self):
        from qgis.core import QgsFeature, QgsGeometry, QgsProject, QgsVectorLayer

        district = QgsVectorLayer("Polygon?crs=EPSG:4326", "district", "memory")
        feat = QgsFeature()
        feat.setGeometry(QgsGeometry.fromWkt("POLYGON((106.7 -6.4, 107.0 -6.4, 107.0 -6.1, 106.7 -6.1, 106.7 -6.4))"))
        district.dataProvider().addFeatures([feat])
        district.updateExtents()
        QgsProject.instance().addMapLayer(district)
        self.addCleanup(QgsProject.instance().removeMapLayer, district.id())
        codes, downloads = self.open_data_chat({"source": "copernicus_dem", "layer": "district"})
        self.assertEqual(codes, ["done"])
        self.assertEqual([round(v, 1) for v in downloads[0]["bbox_wgs84"]], [106.7, -6.4, 107.0, -6.1])

    def test_an_output_folder_that_is_not_connected_is_refused_before_downloading(self):
        codes, downloads = self.open_data_chat({"source": "copernicus_dem", "bbox_wgs84": [106.7, -6.4, 107.0, -6.1],
                                                "output_folder": "C:/not/connected"})
        self.assertEqual((codes, downloads, self.asked, self.ran), (["PATH_NOT_ALLOWED"], [], [], []))

    def test_warnings_of_the_check_reach_the_model(self):
        checked = {"ok": True, "auto_healed": [], "warnings": ["The layers do not overlap."]}
        with mock.patch.object(se, "preflight_check_tool_call", return_value=checked):
            self.assertEqual(self.chat(RENAME, mode="autopilot"), ["done"])
        self.assertEqual(self.payloads[0]["_warnings"], ["The layers do not overlap."])


class OutsideFolderTests(ChatTestCase):
    """Files outside the Connected Folders are asked in every mode, every time."""

    def test_autopilot_asks_every_time_and_shows_the_path(self):
        call = ("add_data", {"uri": OUTSIDE})
        self.assertEqual(self.chat(call, call, mode="autopilot", answers=["allow_once", "deny"]), ["done", "USER_DENIED"])
        self.assertEqual([(q.outside_paths, q.session_key) for q in self.asked], [((OUTSIDE,), None)] * 2)

    def test_session_approval_does_not_cover_outside_files(self):
        self.chat(*(("add_data", {"uri": u}) for u in ("https://e.com/a.geojson", "https://e.com/b.geojson", OUTSIDE)), answers=["allow_session"])
        self.assertEqual([q.outside_paths for q in self.asked], [(), (OUTSIDE,)])

    def test_autopilot_does_not_ask_for_online_data(self):
        self.assertEqual(self.chat(("add_data", {"uri": "https://example.com/a.geojson"}), mode="autopilot"), ["done"])
        self.assertEqual(self.asked, [])


@unittest.skipIf(start_qgis() is None, "needs a headless QGIS (python-qgis)")
class CardTests(unittest.TestCase):
    def card(self, question):
        """(text, visible buttons by name, answers) of the card in the chat."""
        card = widgets.ApprovalRequestCard("c1", "files", {"action": "rename"}, question)
        self.addCleanup(card.deleteLater)
        answers = []
        card.decision_submitted.connect(lambda *a: answers.append(a))
        buttons = {b.text(): b for b in card.findChildren(QPushButton) if not b.isHidden()}
        return "\n".join(lbl.text() for lbl in card.findChildren(QLabel)), buttons, answers

    def test_session_button_says_what_it_covers(self):
        text, buttons, answers = self.card(approval.Approval("write", "files:rename:write"))
        self.assertEqual(list(buttons), ["Allow Once", "Allow for Session", "Deny"])
        self.assertIn("files (rename)", text)
        buttons["Allow for Session"].click()
        self.assertEqual(answers, [("c1", "allow_session")])

    def test_no_session_button_when_every_call_is_asked(self):
        text, buttons, _ = self.card(approval.Approval("destructive", None))
        self.assertEqual(list(buttons), ["Allow Once", "Deny"])
        self.assertIn("files (destructive)", text)
        self.assertNotIn("for Session", text)

    def test_notices_and_paths_are_shown_escaped_and_without_passwords(self):
        question = approval.Approval("write", None, ("lost: <b>x</b>\nsecond line",), ("<i>y</i>", "host=h password=hunter2"))
        text = self.card(question)[0]
        for part in ("lost: &lt;b&gt;x&lt;/b&gt;", "second line", "&lt;i&gt;y&lt;/i&gt;"):
            self.assertIn(part, text)
        self.assertNotIn("hunter2", text)


if __name__ == "__main__":
    unittest.main()
