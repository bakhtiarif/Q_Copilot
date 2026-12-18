# SPDX-License-Identifier: GPL-2.0-or-later
"""Undo puts back only what the AI changed, and leaves the user's own later work alone."""
from __future__ import annotations

import tempfile
import unittest
from unittest import mock

from ._support import load, start_qgis

ckpt = load("core.checkpoints")


def memory_layer(name, n_features=0, crs="EPSG:4326"):
    from qgis.core import QgsFeature, QgsGeometry, QgsPointXY, QgsVectorLayer

    lyr = QgsVectorLayer(f"Point?crs={crs}&field=label:string&field=value:integer", name, "memory")
    feats = []
    for i in range(n_features):
        f = QgsFeature(lyr.fields())
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(106.8 + i, -6.2)))
        f.setAttributes([f"p{i}", i * 10])
        feats.append(f)
    lyr.dataProvider().addFeatures(feats)
    return lyr


@unittest.skipIf(start_qgis() is None, "needs a headless QGIS (python-qgis)")
class UndoTestCase(unittest.TestCase):
    def setUp(self):
        from qgis.core import QgsCoordinateReferenceSystem, QgsProject

        self.proj = QgsProject.instance()
        self.proj.clear()
        self.proj.setCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
        self.addCleanup(self.proj.clear)
        self.mgr = ckpt.CheckpointManager(tempfile.mkdtemp(prefix="qcopilot_test_undo_"))
        self.addCleanup(self.mgr.cleanup)

    def add(self, lyr, group=None):
        self.proj.addMapLayer(lyr, group is None)
        if group is not None:
            group.addLayer(lyr)
        return lyr

    def ai_task(self, change):
        """The AI's task: the state is written down before its first change and again when it finishes."""
        self.mgr.capture("Before set_layer_style")
        change()
        self.mgr.mark_end_of_run()

    def undo(self):
        plan = self.mgr.plan_undo()
        self.assertIsNotNone(plan)
        ok, msg = self.mgr.apply_undo(plan)
        self.assertTrue(ok, msg)
        return plan


class LayerTests(UndoTestCase):
    def test_a_layer_the_ai_added_goes_and_a_layer_the_user_added_later_stays(self):
        mine = self.add(memory_layer("mine"))
        self.ai_task(lambda: self.add(memory_layer("AI buffer")))
        later = self.add(memory_layer("added by me later"))
        plan = self.undo()
        self.assertEqual(plan.changes, ["Remove the layer 'AI buffer' that the AI added"])
        names = sorted(lyr.name() for lyr in self.proj.mapLayers().values())
        self.assertEqual(names, ["added by me later", "mine"])
        self.assertIsNotNone(self.proj.mapLayer(mine.id()))
        self.assertIsNotNone(self.proj.mapLayer(later.id()))

    def test_a_layer_the_ai_removed_comes_back_with_its_id_place_and_features(self):
        group = self.proj.layerTreeRoot().addGroup("Survey")
        self.add(memory_layer("first"), group)
        points = self.add(memory_layer("points", n_features=3), group)
        self.proj.layerTreeRoot().findLayer(points.id()).setItemVisibilityChecked(False)
        lid = points.id()
        self.ai_task(lambda: self.proj.removeMapLayer(lid))
        self.undo()
        back = self.proj.mapLayer(lid)
        self.assertIsNotNone(back)
        self.assertEqual(back.featureCount(), 3)
        self.assertEqual(sorted(f["value"] for f in back.getFeatures()), [0, 10, 20])
        node = self.proj.layerTreeRoot().findLayer(lid)
        self.assertEqual(node.parent().name(), "Survey")
        self.assertEqual([c.name() for c in node.parent().children()], ["first", "points"])
        self.assertFalse(node.itemVisibilityChecked())

    def test_style_and_visibility_go_back_but_a_filter_the_user_set_later_stays(self):
        lyr = self.add(memory_layer("roads", n_features=2))
        node = self.proj.layerTreeRoot().findLayer(lyr.id())

        def ai():
            lyr.setOpacity(0.3)
            lyr.setSubsetString('"value" > 0')
            node.setItemVisibilityChecked(False)

        self.ai_task(ai)
        lyr.setSubsetString('"value" > 5')  # the user's own filter after the AI
        plan = self.undo()
        self.assertAlmostEqual(lyr.opacity(), 1.0)
        self.assertTrue(node.itemVisibilityChecked())
        self.assertEqual(lyr.subsetString(), '"value" > 5')
        self.assertTrue(any("filter" in k and "roads" in k for k in plan.kept), plan.kept)

    def test_unsaved_edits_are_left_in_the_edit_buffer(self):
        from qgis.core import QgsFeature

        lyr = self.add(memory_layer("parcels", n_features=1))
        lyr.startEditing()
        lyr.addFeature(QgsFeature(lyr.fields()))
        self.ai_task(lambda: lyr.setOpacity(0.5))
        plan = self.undo()
        self.assertTrue(lyr.isEditable())
        self.assertTrue(lyr.isModified())
        self.assertEqual(lyr.featureCount(), 2)
        self.assertIn("Ctrl+Z", plan.note)


class ProjectTests(UndoTestCase):
    def layout(self, name):
        from qgis.core import QgsPrintLayout

        lay = QgsPrintLayout(self.proj)
        lay.initializeDefaults()
        lay.setName(name)
        self.proj.layoutManager().addLayout(lay)
        return lay

    def test_layouts_and_the_project_crs_go_back(self):
        from qgis.core import QgsCoordinateReferenceSystem

        self.layout("My map")

        def ai():
            self.layout("AI map")
            self.proj.setCrs(QgsCoordinateReferenceSystem("EPSG:3857"))

        self.ai_task(ai)
        self.undo()
        self.assertEqual([lay.name() for lay in self.proj.layoutManager().printLayouts()], ["My map"])
        self.assertEqual(self.proj.crs().authid(), "EPSG:4326")

    def test_a_layout_the_user_changed_after_the_ai_stays(self):
        lay = self.layout("Report")

        def ai():
            lay.pageCollection().page(0).setPageSize("A3")

        self.ai_task(ai)
        lay.pageCollection().page(0).setPageSize("A5")
        plan = self.undo()
        self.assertEqual(plan.changes, [])
        self.assertTrue(any("Report" in k for k in plan.kept))
        self.assertAlmostEqual(lay.pageCollection().page(0).pageSize().width(), 148, delta=1)


class CheckpointTests(UndoTestCase):
    def test_each_undo_goes_back_one_task_and_a_used_checkpoint_is_gone(self):
        a = self.add(memory_layer("a"))
        self.ai_task(lambda: a.setOpacity(0.5))
        self.ai_task(lambda: a.setOpacity(0.2))
        self.undo()
        self.assertAlmostEqual(a.opacity(), 0.5)
        self.undo()
        self.assertAlmostEqual(a.opacity(), 1.0)
        self.assertIsNone(self.mgr.plan_undo())
        self.assertEqual(self.mgr.list_checkpoints(), [])


@unittest.skipIf(start_qgis() is None, "needs a headless QGIS (python-qgis)")
class UndoButtonTests(UndoTestCase):
    def dock(self):
        dock = load("ui.dock_panel").QCopilotDock(None, load("core.settings").SettingsStore(), load("core.tool_registry").ToolRegistry(),
                                                  chat_store=load("core.chat_store").ChatStore(tempfile.mkdtemp()))
        self.addCleanup(dock.deleteLater)
        self.addCleanup(dock.shutdown_dock)
        return dock

    def test_undo_asks_first_and_says_what_will_change(self):
        dock = self.dock()
        lyr = self.add(memory_layer("roads"))
        dock._capture_auto_checkpoint("Before set_layer_style")
        lyr.setOpacity(0.4)
        dock._on_run_completed("run-1", "done", "Done.", {"thread_id": dock._current_thread_id})
        with mock.patch.object(dock, "_confirm_undo", return_value=False) as ask:
            dock._on_undo_clicked()
        self.assertIn("roads", ask.call_args[0][0])
        self.assertIn("Ctrl+Z", ask.call_args[0][0])
        self.assertAlmostEqual(lyr.opacity(), 0.4)
        with mock.patch.object(dock, "_confirm_undo", return_value=True):
            dock._on_undo_clicked()
        self.assertAlmostEqual(lyr.opacity(), 1.0)
        self.assertFalse(dock._btn_undo.isEnabled())
