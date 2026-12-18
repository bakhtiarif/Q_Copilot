# SPDX-License-Identifier: GPL-2.0-or-later
"""How the chat talks to the model: a refusal, Stop, provider errors, parameters, proxies and long tasks."""
from __future__ import annotations

import http.server
import json
import os
import threading
import time
import unittest
import urllib.request
from unittest import mock

from ._support import load, start_qgis
from .test_session_approval import RENAME, ChatTestCase, _Settings

compat = load("core.compat")
profiles = load("core.profiles")
reg = load("core.tool_registry")
se = load("core.session")


def assert_paired(case, history):
    """Every tool call of the model has an answer right after it, as OpenAI-compatible providers require."""
    for i, msg in enumerate(history):
        ids = [tc["id"] for tc in msg.get("tool_calls") or []]
        if not ids:
            continue
        answers = []
        for nxt in history[i + 1:]:
            if nxt.get("role") != "tool":
                break
            answers.append(nxt["tool_call_id"])
        case.assertEqual(sorted(answers), sorted(ids), f"tool calls without an answer after message {i}")


class DenyTests(ChatTestCase):
    def test_a_denied_step_is_final_and_the_model_answers_in_words(self):
        self.assertEqual(self.chat(RENAME, answers=["deny"]), ["USER_DENIED"])
        self.assertEqual(self.status, "done")
        self.assertEqual(len(self.sent), 2)  # the call, then one answer in words: no retry is forced
        self.assertNotIn("EXECUTION GATE", json.dumps(self.sent))
        self.assertEqual(self.ran, [])


class StopTests(ChatTestCase):
    def test_stop_while_a_question_is_open_leaves_a_history_the_provider_accepts(self):
        self.chat(RENAME, answers=["stop"])
        self.assertEqual(self.status, "cancelled")
        history = self.session._threads["default"]
        assert_paired(self, history)
        self.assertIn("CANCELLED", history[-1]["content"])

    def test_results_of_steps_that_ran_before_stop_are_kept(self):
        self.chat([("add_data", {"uri": "https://e.com/a.geojson"}), RENAME], answers=["allow_once", "stop"])
        history = self.session._threads["default"]
        assert_paired(self, history)
        results = [m["content"] for m in history if m.get("role") == "tool"]
        self.assertIn("done", results[0])
        self.assertIn("CANCELLED", results[1])


class LongTaskTests(unittest.TestCase):
    @staticmethod
    def call(i, size):
        return [{"role": "assistant", "content": None,
                 "tool_calls": [{"id": f"t{i}", "type": "function", "function": {"name": "get_features", "arguments": "{}"}}]},
                {"role": "tool", "tool_call_id": f"t{i}", "content": "x" * size}]

    def test_old_tool_results_of_one_long_task_are_shortened(self):
        history = [{"role": "user", "content": "Always use EPSG:23830. Clip the roads."}]
        for i in range(30):
            history += self.call(i, 10_000)
        out, _ = se.compact_history(history)
        self.assertLess(sum(len(json.dumps(m)) for m in out), 60_000)
        self.assertEqual(out[-1]["content"], "x" * 10_000)  # the newest result stays whole
        self.assertEqual(out[0]["content"], "Always use EPSG:23830. Clip the roads.")
        assert_paired(self, out)

    def test_the_instructions_of_the_user_survive_a_summary(self):
        rule = "Always use EPSG:23830 for every output and name layers in Indonesian."
        history = [{"role": "user", "content": rule}]
        for i in range(30):
            history += [*self.call(i, 3_000), {"role": "assistant", "content": f"Step {i} done. " + "y" * 2_500},
                        {"role": "user", "content": f"Now do task {i + 1}."}]
        out, compacted = se.compact_history(history)
        self.assertTrue(compacted)
        self.assertIn(rule, out[0]["content"])
        assert_paired(self, out)
        for i in range(30, 60):  # the chat goes on and is summarized again
            out += [*self.call(i, 3_000), {"role": "assistant", "content": f"Step {i} done. " + "y" * 2_500},
                    {"role": "user", "content": f"Now do task {i + 1}."}]
        again, compacted = se.compact_history(out)
        self.assertTrue(compacted)
        self.assertIn(rule, again[0]["content"])


@unittest.skipIf(start_qgis() is None, "needs a headless QGIS (python-qgis)")
class TruncatedAnswerTests(unittest.TestCase):
    def test_an_answer_cut_off_by_the_length_limit_says_so(self):
        session = se.QCopilotSession(settings=_Settings("careful"), registry=reg.ToolRegistry(), context_provider=dict)
        self.addCleanup(session.shutdown)
        finished = []
        session.run_completed.connect(lambda *a: finished.append(a))
        cut = {"assistant_message": {"role": "assistant", "content": "The three largest parcels are"}, "truncated": True}
        with mock.patch.object(session, "_stream_completion", return_value=cut):
            session.send_message("What is a buffer?")
            end = time.monotonic() + 10
            while not finished and time.monotonic() < end:
                from qgis.PyQt.QtCore import QCoreApplication
                QCoreApplication.processEvents()
                time.sleep(0.01)
        self.assertIn("cut off", finished[0][2])


# ------------------------------------------------------------------ a fake provider on this computer


class FakeProvider:
    """An OpenAI-compatible server on 127.0.0.1 that answers each request with the next step of `plan`.

    A step is ("status", code, headers, body), ("sse", [chunk, ...]), ("slow_sse", [chunk, ...]) (waits 10 s
    after the first chunk), or ("hang",) (sends nothing for 10 s)."""

    def __init__(self, plan):
        self.plan, self.bodies, self.paths = list(plan), [], []
        owner = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_a):
                pass

            def do_GET(self):
                owner.paths.append(self.path)
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"ok")

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                owner.bodies.append(json.loads(self.rfile.read(length) or b"{}"))
                owner.paths.append(self.path)
                step = owner.plan.pop(0) if len(owner.plan) > 1 else owner.plan[0]
                kind = step[0]
                if kind == "hang":
                    time.sleep(10)
                    return
                if kind == "status":
                    _kind, code, headers, body = step
                    data = body.encode("utf-8")
                    self.send_response(code)
                    for k, v in headers.items():
                        self.send_header(k, v)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                for i, chunk in enumerate(step[1]):
                    self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode("utf-8"))
                    self.wfile.flush()
                    if kind == "slow_sse" and i == 0:
                        time.sleep(10)
                self.wfile.write(b"data: [DONE]\n\n")

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def text_chunks(text, finish="stop"):
    return [{"choices": [{"delta": {"content": text}}]}, {"choices": [{"delta": {}, "finish_reason": finish}]}]


ERROR = '{"error": {"message": "%s"}}'


@unittest.skipIf(start_qgis() is None, "needs a headless QGIS (python-qgis)")
class ProviderTestCase(unittest.TestCase):
    def provider(self, *plan):
        fake = FakeProvider(plan)
        self.addCleanup(fake.close)
        return fake

    def profile(self, fake, **kw):
        return profiles.ProviderProfile(id="t", name="Fake", provider_kind="local", base_url=f"{fake.url}/v1", model="m", **kw)

    def ask(self, fake, cancel_after=None, **kw):
        """Sends one request; returns (result or exception, seconds it took)."""
        session = se.QCopilotSession(settings=_Settings("careful"), registry=reg.ToolRegistry(), context_provider=dict)
        self.addCleanup(session.shutdown)
        cancel = threading.Event()
        if cancel_after is not None:
            threading.Timer(cancel_after, cancel.set).start()
        t0 = time.monotonic()
        try:
            out = session._stream_completion("r1", self.profile(fake, **kw), [{"role": "user", "content": "hi"}], [], "medium", cancel, {})
        except Exception as exc:
            out = exc
        return out, time.monotonic() - t0


class ProviderErrorTests(ProviderTestCase):
    def test_a_busy_provider_is_asked_again_after_retry_after(self):
        fake = self.provider(("status", 429, {"Retry-After": "1"}, ERROR % "Rate limit reached"), ("sse", text_chunks("Hello")))
        out, took = self.ask(fake)
        self.assertEqual(out["assistant_message"]["content"], "Hello")
        self.assertEqual(len(fake.bodies), 2)
        self.assertGreaterEqual(took, 0.9)

    def test_after_three_tries_the_error_of_the_provider_is_shown(self):
        fake = self.provider(("status", 503, {"Retry-After": "0"}, ERROR % "Server overloaded"))
        out, _ = self.ask(fake)
        self.assertIsInstance(out, RuntimeError)
        self.assertIn("503", str(out))
        self.assertIn("Server overloaded", str(out))
        self.assertEqual(len(fake.bodies), 3)

    def test_an_error_inside_the_stream_is_shown(self):
        fake = self.provider(("sse", [{"choices": [{"delta": {"content": "Hel"}}]}, {"error": {"message": "Upstream model crashed"}}]))
        out, _ = self.ask(fake)
        self.assertIsInstance(out, RuntimeError)
        self.assertIn("Upstream model crashed", str(out))

    def test_an_answer_cut_off_by_the_length_limit_is_marked(self):
        out, _ = self.ask(self.provider(("sse", text_chunks("The three largest", finish="length"))))
        self.assertTrue(out.get("truncated"))


class ParameterTests(ProviderTestCase):
    def test_temperature_is_sent_only_when_set_and_zero_stays_zero(self):
        fake = self.provider(("sse", text_chunks("ok")))
        self.ask(fake)
        self.ask(fake, temperature=0.0)
        self.assertNotIn("temperature", fake.bodies[0])
        self.assertEqual(fake.bodies[1]["temperature"], 0.0)
        self.assertEqual(profiles.ProviderProfile.from_dict({"temperature": 0}).temperature, 0.0)
        self.assertIsNone(profiles.ProviderProfile.from_dict({}).temperature)

    def test_a_parameter_the_model_refuses_is_left_out(self):
        refused = ERROR % "Unsupported parameter: 'temperature' is not supported with this model."
        fake = self.provider(("status", 400, {}, refused), ("sse", text_chunks("ok")))
        out, _ = self.ask(fake, temperature=0.2)
        self.assertEqual(out["assistant_message"]["content"], "ok")
        self.assertNotIn("temperature", fake.bodies[1])

    def test_max_tokens_becomes_max_completion_tokens_when_the_model_asks(self):
        refused = ERROR % "Unsupported parameter: 'max_tokens' is not supported with this model. Use 'max_completion_tokens' instead."
        fake = self.provider(("status", 400, {}, refused), ("sse", text_chunks("ok")))
        self.ask(fake, max_tokens=500)
        self.assertEqual(fake.bodies[0]["max_tokens"], 500)
        self.assertNotIn("max_tokens", fake.bodies[1])
        self.assertEqual(fake.bodies[1]["max_completion_tokens"], 500)


class StopNowTests(ProviderTestCase):
    def test_stop_while_the_provider_is_silent_returns_at_once(self):
        out, took = self.ask(self.provider(("hang",)), cancel_after=0.3)
        self.assertLess(took, 2.5)
        self.assertNotIsInstance(out, Exception)

    def test_stop_during_a_slow_answer_returns_at_once(self):
        out, took = self.ask(self.provider(("slow_sse", text_chunks("Hello"))), cancel_after=0.5)
        self.assertLess(took, 2.5)
        self.assertNotIsInstance(out, Exception)


class ProxyTests(ProviderTestCase):
    """Chats with a model on this computer or the local network never pass a proxy (they would leave the PC)."""

    def setUp(self):
        self.proxy = self.provider(("status", 502, {}, ERROR % "proxy"))
        self.target = self.provider(("sse", text_chunks("ok")))
        env = {k: v for k, v in os.environ.items() if k.lower() not in ("no_proxy", "http_proxy", "https_proxy")}
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def get(self, net_config):
        with compat.open_url_with_qgis_net(urllib.request.Request(f"{self.target.url}/v1/models"), timeout=5, net_config=net_config) as resp:
            return resp.read()

    def test_the_qgis_proxy_is_not_used_for_this_computer(self):
        self.assertEqual(self.get({"proxy_url": self.proxy.url}), b"ok")
        self.assertEqual(self.proxy.paths, [])

    def test_the_windows_or_environment_proxy_is_not_used_for_this_computer(self):
        os.environ["HTTP_PROXY"] = self.proxy.url
        self.assertEqual(self.get({}), b"ok")
        self.assertEqual(self.proxy.paths, [])

    def test_the_exclude_list_of_qgis_is_followed(self):
        cfg = {"proxy_url": "http://proxy.example:3128", "no_proxy_urls": ["https://intranet.example"]}
        self.assertIsNone(compat.proxy_for_url("https://intranet.example/v1/chat/completions", cfg))
        self.assertIsNone(compat.proxy_for_url("http://192.168.1.20:8000/v1", cfg))
        self.assertEqual(compat.proxy_for_url("https://api.openai.com/v1", cfg), "http://proxy.example:3128")

    def test_the_exclude_list_is_read_from_the_qgis_settings(self):
        from qgis.core import QgsSettings

        qs = QgsSettings()
        keys = ("proxy/proxyEnabled", "proxy/proxyHost", "proxy/proxyPort", "proxy/noProxyUrls")
        old = {k: qs.value(k) for k in keys}
        self.addCleanup(lambda: [qs.setValue(k, v) if v is not None else qs.remove(k) for k, v in old.items()])
        for k, v in zip(keys, ("true", "proxy.example", "3128", ["https://intranet.example"])):
            qs.setValue(k, v)
        cfg = compat.capture_qgis_net_config()
        self.assertEqual(cfg["proxy_url"], "http://proxy.example:3128")
        self.assertEqual(cfg["no_proxy_urls"], ["https://intranet.example"])


class BaseUrlTests(unittest.TestCase):
    def test_plain_http_is_refused_for_internet_addresses(self):
        err = profiles.validate_base_url("http://api.example.com/v1")
        self.assertIn("https://", err or "")

    def test_plain_http_is_fine_on_this_computer_and_the_local_network(self):
        for url in ("http://127.0.0.1:11434/v1", "http://localhost:1234/v1", "http://192.168.1.20:8000/v1",
                    "http://10.0.0.5/v1", "http://gpu-box:8000/v1", "http://llm.local:8000/v1", "https://api.example.com/v1"):
            with self.subTest(url=url):
                self.assertIsNone(profiles.validate_base_url(url))
