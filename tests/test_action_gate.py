# SPDX-License-Identifier: GPL-2.0-or-later
"""The execution gate must catch commands (English and Indonesian) without forcing tools on plain questions."""
from __future__ import annotations

import unittest

from ._support import load

needs_action = load("core.session").prompt_requires_action_execution


class ActionGateTests(unittest.TestCase):
    def check(self, expected: bool, prompts: tuple[str, ...]) -> None:
        for prompt in prompts:
            with self.subTest(prompt):
                self.assertIs(needs_action(prompt), expected)

    def test_english_commands(self):
        self.check(True, (
            "Create a hillshade from the DEM",
            "Add a population column",
            "calculate the area of each parcel",
            "Delete the empty features",
            "Please change the colour of Roads to red",
            "Can you show the roads?",
            "Could you please hide the basemap",
            "I want you to rename this column",
            "I need to save the project",
            "Use the DEM to generate contours",
            "Check the parcels, then delete duplicates",
            "Open the project in D:/data",
            "Turn off the satellite image",
            "Continue the remaining unfinished tasks (starting from x) in this project.",
        ))

    def test_question_followed_by_a_command(self):
        self.check(True, (
            "What is NDVI? Create it from this image",
            "Explain the result, then add a new column",
            "What are the empty rows? Delete them",
        ))

    def test_english_questions_are_not_forced(self):
        self.check(False, (
            "How do I create a hillshade?",
            "How to add a column in QGIS?",
            "How can I delete a feature?",
            "What's the difference between add and delete?",
            "What are the steps to create a map?",
            "Explain how QGIS can calculate area",
            "Which features should I delete?",
            "Why did the area change?",
            "Is this an open data set?",
            "How many roads are there?",
            "Thanks",
            "",
        ))

    def test_concept_questions_about_gis_operations_are_not_forced(self):
        self.check(False, (
            "apa itu buffer?",
            "Apa bedanya clip dan intersect?",
            "apa perbedaan clip, intersect, dan dissolve?",
            "Apa fungsi dissolve di QGIS?",
            "jelaskan cara buat buffer",
            "Tolong jelaskan apa itu overlay",
            "bagaimana cara hapus dan tambah field?",
            "gimana cara clip layer?",
            "kapan pakai reproject?",
            "Buffer itu apa?",
            "Apa itu clip? Apa itu buffer?",
            "What is a buffer?",
            "How do I clip a layer?",
            "Can you explain what dissolve does?",
            "When should I reproject?",
            "What's the difference between buffer and clip?",
            "Explain how to buffer and clip the layer",
            "Hi, what is a spatial join?",
        ))

    def test_concept_question_with_a_real_command(self):
        self.check(True, (
            "Apa itu buffer? Buatkan 100 m dari layer jalan",
            "Jelaskan hasilnya, lalu clip layer jalan",
            "jelaskan NDVI dan buatkan petanya",
            "Jelaskan temuannya, hapus feature kosong",
            "Apa itu dissolve? Tolong jalankan di layer desa",
            "What is a buffer? Buffer the roads by 100 m",
            "Explain the result and clip the layer",
            "What does dissolve do? Then dissolve this layer",
        ))

    def test_plain_gis_commands_still_need_tools(self):
        self.check(True, ("Buffer layer jalan 100 m", "clip layer jalan dengan batas desa", "Clip roads with the boundary",
                          "Tolong reproject ke UTM", "Bisa buatkan buffer 50 m?", "Can you clip this layer?"))

    def test_indonesian_is_unchanged(self):
        self.check(True, ("Buat hillshade dari DEM", "tambahkan kolom populasi", "hitung luas", "hapus feature kosong",
                          "Apa itu NDVI? Buatkan dari citra ini", "lanjutkan"))
        self.check(False, ("apa itu NDVI?", "kenapa hasilnya berbeda?", "terima kasih"))


if __name__ == "__main__":
    unittest.main()
