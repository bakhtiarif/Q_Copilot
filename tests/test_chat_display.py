# SPDX-License-Identifier: GPL-2.0-or-later
"""What the chat shows: answers as written, links that cannot start programs, durations, permission cards."""
from __future__ import annotations

import unittest
from unittest import mock

from ._support import load, start_qgis

approval = load("core.approval")
guard = load("core.output_guard")


class AnswerTextTests(unittest.TestCase):
    """The answer of the model is shown as written; only the hidden follow-up block is taken out."""

    def test_words_sentences_and_paths_are_left_alone(self):
        for text in ("Berikutnya, layer jalan dipotong dengan batas desa.",
                     "Great Britain uses EPSG:27700.",
                     "Saya sudah memeriksa layer jalan dan menemukan 12 geometry invalid.",
                     "File ada di D:/proyek/berkas bentuk/jalan.shp",
                     "Tentu saja, ini hasilnya.\n\n---\n\nSemoga membantu!"):
            with self.subTest(text=text):
                self.assertEqual(guard.scrub_ai_slop(text), text)

    def test_wide_tables_keep_every_column(self):
        table = "| a | b | c | d | e | f |\n|---|---|---|---|---|---|\n| 1 | 2 | 3 | 4 | 5 | 6 |"
        self.assertEqual(guard.scrub_ai_slop(table), table)

    def test_the_follow_up_block_is_taken_out(self):
        text = 'Done.\n<next_actions>[{"label": "x", "prompt": "y"}]</next_actions>'
        self.assertEqual(guard.scrub_ai_slop(text), "Done.")


@unittest.skipIf(start_qgis() is None, "needs a headless QGIS (python-qgis)")
class DisplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.widgets = load("ui.chat_widgets")
        cls.theme = load("ui.theme")

    def test_durations_never_show_60_seconds(self):
        fmt = self.widgets.format_duration
        self.assertEqual([fmt(s) for s in (14.2, 59.96, 75, 119.6, 3599.7, 3725)],
                         ["14.2s", "1m 00s", "1m 15s", "2m 00s", "1h 00m", "1h 02m"])

    def test_wide_tables_show_every_column(self):
        table = "| a | b | c | d | e | f |\n|---|---|---|---|---|---|\n| 1 | 2 | 3 | 4 | 5 | 6 |"
        html = self.widgets.markdown_to_html(table, self.theme.detect_qgis_theme())
        self.assertEqual(html.count("<th"), 6)
        self.assertEqual(html.count("<td"), 6)

    def test_links_only_open_web_pages_and_local_files_only_their_folder(self):
        from qgis.PyQt.QtCore import QUrl

        opened = []
        with mock.patch.object(self.widgets.QDesktopServices, "openUrl", side_effect=lambda url: opened.append(url)):
            for link in ("https://example.com/report", "file:///C:/data/tools/program.exe",
                         "javascript:alert(1)", "ms-settings:privacy", "\\\\server\\share\\run.bat"):
                self.widgets.open_chat_link(link)
        self.assertEqual([u.toString() for u in opened],
                         ["https://example.com/report", QUrl.fromLocalFile("C:/data/tools").toString()])

    def test_answer_cards_do_not_open_links_by_themselves(self):
        card = self.widgets.AssistantMessageCard(self.theme.detect_qgis_theme())
        self.assertFalse(card._body.openExternalLinks())

    def test_the_permission_card_shows_the_sql_to_run(self):
        card = self.widgets.ApprovalRequestCard(
            "c1", "connection_query_or_write", {"action": "sql_query", "connection": "Kantor", "sql": "DROP TABLE persil"},
            approval.Approval("destructive", None))
        from qgis.PyQt.QtWidgets import QLabel

        texts = " ".join(lbl.text() for lbl in card.findChildren(QLabel))
        self.assertIn("DROP TABLE persil", texts)
        self.assertIn("destructive", texts)
