# SPDX-License-Identifier: GPL-2.0-or-later
"""The chat panel: answers stay in their chat, chats are saved per project, and the panel opens only when wanted."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ._support import load, start_qgis

approval = load("core.approval")
store_mod = load("core.chat_store")
reg = load("core.tool_registry")


@unittest.skipIf(start_qgis() is None, "needs a headless QGIS (python-qgis)")
class PanelTestCase(unittest.TestCase):
    def setUp(self):
        from qgis.core import QgsProject

        self.dock_mod = load("ui.dock_panel")
        self.settings = load("core.settings").SettingsStore()
        self.folder = Path(tempfile.mkdtemp(prefix="qcopilot_test_chats_"))
        self.store = store_mod.ChatStore(self.folder / "chats")
        QgsProject.instance().clear()
        QgsProject.instance().setFileName(str(self.folder / "parcels.qgz"))
        self.addCleanup(QgsProject.instance().clear)

    def dock(self):
        dock = self.dock_mod.QCopilotDock(None, self.settings, reg.ToolRegistry(), chat_store=self.store)
        self.addCleanup(dock.deleteLater)
        self.addCleanup(dock.shutdown_dock)
        self.sent = []
        runs = iter(f"run-{i}" for i in range(1, 100))
        dock.session.send_message = lambda text, **kw: self.sent.append((text, kw)) or next(runs)
        return dock

    @staticmethod
    def ask(dock, prompt, answer, history=None):
        """The user sends `prompt` in the open chat; the model answers `answer`."""
        tid = dock._current_thread_id
        dock._input.setPlainText(prompt)
        dock._on_send_or_stop()
        run_id = next(r for r, t in dock._run_threads.items() if t == tid)
        dock.session._threads[tid] = history or [{"role": "user", "content": prompt}, {"role": "assistant", "content": answer}]
        dock._on_token_received(run_id, answer)
        dock._on_run_completed(run_id, "done", answer, {"thread_id": tid})
        return tid


class RoutingTests(PanelTestCase):
    def test_answers_and_questions_go_to_the_chat_that_asked(self):
        dock = self.dock()
        dock._input.setPlainText("Load the roads")
        dock._on_send_or_stop()
        first = dock._current_thread_id
        dock._start_new_thread()
        second = dock._current_thread_id
        dock._on_token_received("run-1", "Loading...")
        dock._on_approval_needed("run-1", "c1", "add_data", {"uri": "roads.gpkg"}, approval.Approval("write", None))
        dock._on_run_completed("run-1", "done", "Loaded.", {"thread_id": first})
        self.assertEqual(len(dock._stream_cards[first]), 3)  # the question, the answer, the permission card
        self.assertEqual(dock._stream_cards.get(second, []), [])

    def test_a_new_chat_does_not_stop_the_running_task(self):
        dock = self.dock()
        with mock.patch.object(dock.session, "is_running", return_value=True), \
                mock.patch.object(dock.session, "cancel_run") as cancel:
            dock._start_new_thread()
        cancel.assert_not_called()

    def test_a_suggestion_keeps_the_text_being_typed(self):
        dock = self.dock()
        dock._input.setPlainText("my half-written question")
        dock.submit_external_prompt("Continue the remaining tasks")
        self.assertEqual(dock._input.toPlainText(), "my half-written question")
        self.assertEqual(self.sent[0][0], "Continue the remaining tasks")


class SavedChatTests(PanelTestCase):
    def test_chats_come_back_when_the_project_is_opened_again(self):
        dock = self.dock()
        tid = self.ask(dock, "Count the parcels", "There are 12 parcels.")
        dock._rename_chat(tid, "Parcel count")
        again = self.dock()
        self.assertEqual(again._cb_threads.itemText(0), "Parcel count")
        restored = again._cb_threads.itemData(0)
        self.assertEqual(len(again._stream_cards[restored]), 2)
        self.assertEqual(again.session._threads[restored][-1]["content"], "There are 12 parcels.")

    def test_each_project_has_its_own_chats(self):
        from qgis.core import QgsProject

        dock = self.dock()
        self.ask(dock, "Count the parcels", "There are 12 parcels.")
        QgsProject.instance().setFileName(str(self.folder / "roads.qgz"))
        dock._on_project_changed()
        self.assertEqual(dock._cb_threads.count(), 1)
        self.assertEqual(dock._stream_cards.get(dock._current_thread_id, []), [])
        QgsProject.instance().setFileName(str(self.folder / "parcels.qgz"))
        dock._on_project_changed()
        self.assertEqual(len(dock._stream_cards[dock._current_thread_id]), 2)

    def test_a_deleted_chat_is_gone_from_the_disk(self):
        dock = self.dock()
        tid = self.ask(dock, "Count the parcels", "There are 12 parcels.")
        dock._delete_chat(tid, confirm=False)
        key = store_mod.ChatStore.project_key(str(self.folder / "parcels.qgz"))
        self.assertEqual(self.store.load(key), [])
        self.assertEqual(dock._cb_threads.count(), 1)  # an empty chat is left to type in

    def test_a_chat_is_exported_as_markdown(self):
        dock = self.dock()
        tid = self.ask(dock, "Count the parcels", "There are 12 parcels.")
        text = dock.chat_markdown(tid)
        self.assertIn("Count the parcels", text)
        self.assertIn("There are 12 parcels.", text)

    def test_images_are_not_written_to_the_disk(self):
        dock = self.dock()
        image = {"role": "user", "content": [{"type": "text", "text": "What is this?"},
                                             {"type": "image_url", "image_url": {"url": "data:image/png;base64," + "A" * 5000}}]}
        self.ask(dock, "What is this?", "A map.", history=[image, {"role": "assistant", "content": "A map."}])
        saved = "".join(p.read_text(encoding="utf-8") for p in (self.folder / "chats").glob("*.json"))
        self.assertNotIn("base64", saved)
        self.assertIn("A map.", saved)


class StoreTests(unittest.TestCase):
    def test_a_damaged_file_gives_no_chats_instead_of_an_error(self):
        folder = Path(tempfile.mkdtemp(prefix="qcopilot_test_chats_"))
        store = store_mod.ChatStore(folder)
        (folder / f"{store.project_key('C:/a.qgz')}.json").write_text("{not json", encoding="utf-8")
        self.assertEqual(store.load(store.project_key("C:/a.qgz")), [])

    def test_unsaved_projects_share_one_key_and_paths_are_not_in_the_file_name(self):
        self.assertEqual(store_mod.ChatStore.project_key(""), "unsaved")
        key = store_mod.ChatStore.project_key("D:/Secret project/plan.qgz")
        self.assertNotIn("Secret", key)
        self.assertEqual(key, store_mod.ChatStore.project_key("D:/Secret project/plan.qgz"))


@unittest.skipIf(start_qgis() is None, "needs a headless QGIS (python-qgis)")
class PanelAtStartTests(unittest.TestCase):
    def plugin(self):
        from qgis.PyQt.QtWidgets import QMainWindow

        win = QMainWindow()

        class FakeIface:
            def mainWindow(self):
                return win

            def addToolBar(self, name):
                return win.addToolBar(name)

            def addPluginToMenu(self, *_a):
                pass

            def removePluginMenu(self, *_a):
                pass

            def addTabifiedDockWidget(self, area, dock, raiseTab=False):
                win.addDockWidget(area, dock)

            def removeDockWidget(self, dock):
                win.removeDockWidget(dock)

        win.show()
        plugin = load("plugin").QCopilotPlugin(FakeIface())
        plugin.initGui()
        self.addCleanup(win.deleteLater)
        self.addCleanup(plugin.unload)
        return plugin, win

    def test_the_panel_stays_closed_once_the_user_closed_it(self):
        load("core.settings").SettingsStore().set("panel_open", "")  # as on the first start
        plugin, win = self.plugin()
        self.assertTrue(plugin.dock.isVisibleTo(win))  # first start: the panel is shown
        plugin.dock.close()
        plugin.unload()
        plugin, win = self.plugin()
        self.assertFalse(plugin.dock.isVisibleTo(win))
        plugin.toggle_dock()
        plugin.unload()
        plugin, win = self.plugin()
        self.assertTrue(plugin.dock.isVisibleTo(win))
