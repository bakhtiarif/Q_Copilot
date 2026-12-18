# SPDX-License-Identifier: GPL-2.0-or-later
"""What the chat shows: answers as written, links that cannot start programs, durations, permission cards."""
from __future__ import annotations

import unittest
from unittest import mock

from ._support import load, start_qgis

approval = load("core.approval")
guard = load("core.output_guard")

# the answer of the screenshot that ran off the right edge of the chat
ANSWER = """## Rekomendasi: jangan join 1:N langsung ke shapefile
Join field-value biasa (`native:joinattributestable`) akan mereplikasi tiap point per baris fasilitas: 686 point → **11.562 feature** (pelabuhan dengan 169 fasilitas seperti `712.32.39` di-replikasi 169 kali). Selain itu format shapefile (DBF) membatasi nama field 10 karakter, nilai teks 254 karakter, dan tidak mendukung relasi.
**Opsi A — Field agregat per kelompok (terbaik untuk peta tematik)**
Tambahkan field numerik di layer point, satu kolom per kelompok, pakai expression `aggregate()`:
```
n_pokok       = aggregate('pipp_02_fasilitas', 'count', "id_pelabuhan",
                          "id_pelabuhan" = attribute(@current_feature, 'id_pelab')
                          AND "kelompok" = 'Pokok')
```
Join dilakukan on-demand di QGIS (Project Properties → Relations) atau via form popup, `aggregate('count', "id_pelabuhan", "id_pelab")` sebagai field.
| kelompok | Jumlah row | Padanan di halaman detail |
|---|---|---|
| Pokok | 2.969 | Tab "Pokok" (Revetment, Dermaga, Kolam Pelabuhan, Jalan) |
"""
LONG_LABEL = "Buat field agregat n_pokok, n_fungsional dan n_penunjang di layer point pelabuhan lalu beri warna"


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

    def test_a_long_follow_up_label_is_kept_whole(self):
        text = 'Done.\n<next_actions>[{"label": "%s", "prompt": "Run native:buffer on pelabuhan"}]</next_actions>' % LONG_LABEL
        self.assertEqual([c["label"] for c in guard.extract_and_validate_next_actions(text)], [LONG_LABEL])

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




@unittest.skipIf(start_qgis() is None, "needs a headless QGIS (python-qgis)")
class ChatWidthTests(unittest.TestCase):
    """Answers and follow-up options wrap to the width of the chat; nothing runs off the right edge."""

    @classmethod
    def setUpClass(cls):
        cls.widgets = load("ui.chat_widgets")
        cls.theme = load("ui.theme")

    def card(self, chips=({"label": LONG_LABEL, "prompt": "Add the three count fields to pelabuhan"},)):
        card = self.widgets.AssistantMessageCard(self.theme.detect_qgis_theme())
        card.finalize_response(ANSWER, list(chips), "ok", {})
        self.clicked = []
        card.action_chip_clicked.connect(self.clicked.append)
        return card

    def chips(self, card):
        return card.findChildren(self.widgets.ActionChip)

    def show_in_chat(self, card, width):
        from qgis.PyQt.QtWidgets import QApplication

        scroll, _container, vlay = self.widgets.new_chat_stream()
        self.addCleanup(scroll.deleteLater)
        vlay.insertWidget(0, card)
        scroll.resize(width, 700)
        scroll.show()
        QApplication.processEvents()
        return scroll

    def test_an_option_shows_its_whole_text_and_wraps_when_narrow(self):
        card = self.card()
        self.show_in_chat(card, 420)
        chip = self.chips(card)[0]
        self.assertIn(LONG_LABEL, chip.text())
        self.assertNotIn("\u2026", chip.text())
        one_line = chip.fontMetrics().height()
        self.assertGreater(chip.height(), 2 * one_line)

    def test_click_enter_and_space_send_the_prompt_once_each(self):
        from qgis.PyQt.QtCore import QEvent, QPointF, Qt
        from qgis.PyQt.QtGui import QKeyEvent, QMouseEvent

        card = self.card()
        chip = self.chips(card)[0]
        pos = QPointF(5, 5)
        left = getattr(Qt, "MouseButton", Qt).LeftButton
        none = getattr(Qt, "KeyboardModifier", Qt).NoModifier
        release = getattr(QEvent, "Type", QEvent).MouseButtonRelease
        chip.mouseReleaseEvent(QMouseEvent(release, pos, pos, left, left, none))
        press = getattr(QEvent, "Type", QEvent).KeyPress
        for key in (getattr(Qt, "Key", Qt).Key_Return, getattr(Qt, "Key", Qt).Key_Space):
            chip.keyPressEvent(QKeyEvent(press, key, none))
        self.assertEqual(self.clicked, ["Add the three count fields to pelabuhan"] * 3)

    def test_the_answer_never_runs_off_the_right_edge(self):
        for width in (420, 900):
            with self.subTest(width=width):
                scroll = self.show_in_chat(self.card(), width)
                self.assertLessEqual(scroll.widget().width(), scroll.viewport().width())
                self.assertFalse(scroll.horizontalScrollBar().isVisible())
