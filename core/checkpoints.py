# SPDX-License-Identifier: GPL-2.0-or-later
"""Undo for Q-Copilot: puts back only what the AI changed in the project (`core/checkpoints.py`).

The project state is written down before the first change of an AI task and again when the task ends. Undo compares
three states (before the AI, after the AI, now) and puts something back only when the AI changed it and nobody changed
it since, so the user's own later work stays. Layers keep their IDs, so joins, relations, map themes and layouts that
refer to them keep working. Edit buffers are never touched, and files the AI wrote stay as they are."""
from __future__ import annotations

import logging
import os
import shutil
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsFeature,
    QgsLayerTree,
    QgsMapLayer,
    QgsPrintLayout,
    QgsProject,
    QgsReadWriteContext,
    QgsVectorFileWriter,
    QgsVectorLayer,
)
from qgis.PyQt.QtXml import QDomDocument

from .compat import release_qgis_handle, stop_and_wait_canvas_rendering

_LOG = logging.getLogger("q_copilot")

UNDO_NOTE = ("Unsaved edits in layers (Toggle Editing) are not touched: undo those with Ctrl+Z in QGIS. "
             "Files the AI saved, exported or deleted stay as they are.")
_ASPECT_WORDS = {"name": "name", "style": "style", "subset": "filter", "visible": "visibility", "crs": "CRS"}


def _style_categories() -> Any:
    enum = getattr(QgsMapLayer, "StyleCategory", QgsMapLayer)
    cats = None
    for name in ("Symbology", "Symbology3D", "Labeling", "Rendering", "Diagrams"):
        value = getattr(enum, name, None)
        if value is not None:
            cats = value if cats is None else cats | value
    return cats


_STYLE_CATEGORIES = _style_categories()


def _style_xml(layer: Any) -> str:
    doc = QDomDocument("qgis")
    layer.exportNamedStyle(doc, QgsReadWriteContext(), _STYLE_CATEGORIES)
    return doc.toString()


def _layer_xml(proj: Any, layer: Any) -> str:
    ctx = QgsReadWriteContext()
    ctx.setPathResolver(proj.pathResolver())
    doc = QDomDocument("qgis")
    elem = doc.createElement("maplayer")
    layer.writeLayerXml(elem, doc, ctx)
    doc.appendChild(elem)
    return doc.toString()


def _layout_xml(layout: Any) -> str:
    doc = QDomDocument()
    doc.appendChild(layout.writeXml(doc, QgsReadWriteContext()))
    return doc.toString()


def _crs_text(crs: Any) -> str:
    return crs.toWkt() if crs is not None and crs.isValid() else ""


def _tree_place(proj: Any, layer_id: str) -> tuple[list[str], int, bool]:
    """Group path, position in the group and the check box of a layer in the Layers panel."""
    node = proj.layerTreeRoot().findLayer(layer_id)
    if node is None or node.parent() is None:
        return [], -1, True
    parent = node.parent()
    index = next((i for i, ch in enumerate(parent.children())
                  if QgsLayerTree.isLayer(ch) and ch.layerId() == layer_id), -1)
    path: list[str] = []
    while parent is not None and parent.parent() is not None:
        path.insert(0, parent.name())
        parent = parent.parent()
    return path, index, bool(node.itemVisibilityChecked())


def _save_memory_features(layer: Any, folder: Path, idx: int) -> str:
    """Copies the features of a memory layer to a GeoPackage, because a project never stores them."""
    path = folder / f"memory_{idx:04d}.gpkg"
    opts = QgsVectorFileWriter.SaveVectorOptions()
    opts.driverName, opts.fileEncoding = "GPKG", "UTF-8"
    res = QgsVectorFileWriter.writeAsVectorFormatV3(layer, str(path), QgsProject.instance().transformContext(), opts)
    code = res[0] if isinstance(res, (tuple, list)) else res
    no_error = getattr(getattr(QgsVectorFileWriter, "WriterError", QgsVectorFileWriter), "NoError")
    return str(path) if code == no_error and path.is_file() else ""


def _load_memory_features(layer: Any, path: str) -> None:
    src = QgsVectorLayer(path, "undo copy", "ogr")
    try:
        if not src.isValid():
            return
        names = [n for n in layer.fields().names() if src.fields().indexOf(n) >= 0]
        feats = []
        for sf in src.getFeatures():
            ft = QgsFeature(layer.fields())
            if sf.hasGeometry():
                ft.setGeometry(sf.geometry())
            for n in names:
                ft.setAttribute(n, sf[n])
            feats.append(ft)
        layer.dataProvider().addFeatures(feats)
        layer.updateExtents()
    finally:
        del src
        release_qgis_handle()


def _layer_state(proj: Any, layer: Any, *, folder: Path | None, idx: int) -> dict[str, Any]:
    path, index, visible = _tree_place(proj, layer.id())
    subset = getattr(layer, "subsetString", None)
    state: dict[str, Any] = {
        "name": layer.name(),
        "style": _style_xml(layer),
        "subset": str(subset() or "") if callable(subset) else "",
        "visible": visible,
        "crs": _crs_text(layer.crs()),
        "group": path,
        "index": index,
    }
    if folder is not None:  # the state before the AI: enough to bring the layer back if the AI removes it
        state["xml"] = _layer_xml(proj, layer)
        if layer.providerType() == "memory" and isinstance(layer, QgsVectorLayer):
            state["features"] = _save_memory_features(layer, folder, idx)
    return state


def _project_state(proj: Any, folder: Path | None = None) -> dict[str, Any]:
    layers = {str(lid): _layer_state(proj, lyr, folder=folder, idx=i)
              for i, (lid, lyr) in enumerate(proj.mapLayers().items()) if lyr is not None}
    layouts = {lay.name(): _layout_xml(lay) for lay in proj.layoutManager().printLayouts()}
    crs = proj.crs()
    return {"layers": layers, "layouts": layouts, "crs": _crs_text(crs),
            "crs_label": (crs.authid() or crs.description()) if crs.isValid() else "none"}


@dataclass
class CheckpointRecord:
    id: str
    label: str
    created_at: float
    folder: str
    before: dict[str, Any]
    after: dict[str, Any] | None = None


@dataclass
class UndoStep:
    text: str
    apply: Callable[[], None]


@dataclass
class UndoPlan:
    checkpoint_id: str
    label: str
    steps: list[UndoStep] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)
    note: str = UNDO_NOTE

    @property
    def changes(self) -> list[str]:
        return [s.text for s in self.steps]


def _remove_layer(proj: Any, layer_id: str) -> None:
    proj.removeMapLayer(layer_id)


def _place_in_tree(proj: Any, layer_id: str, path: list[str], index: int, visible: bool) -> None:
    root = proj.layerTreeRoot()
    node = root.findLayer(layer_id)
    if node is None:
        return
    group = root
    for name in path:
        nxt = next((c for c in group.children() if QgsLayerTree.isGroup(c) and c.name() == name), None)
        if nxt is None:
            break
        group = nxt
    clone = node.clone()
    clone.setItemVisibilityChecked(visible)
    group.insertChildNode(max(0, min(index if index >= 0 else 0, len(group.children()))), clone)
    node.parent().removeChildNode(node)  # the clone keeps the layer in the project


def _bring_back_layer(proj: Any, layer_id: str, state: dict[str, Any]) -> None:
    doc = QDomDocument()
    doc.setContent(str(state.get("xml") or ""))
    if not proj.readLayer(doc.documentElement()) or proj.mapLayer(layer_id) is None:
        raise RuntimeError("QGIS could not read the layer back")
    if state.get("features"):
        _load_memory_features(proj.mapLayer(layer_id), str(state["features"]))
    _place_in_tree(proj, layer_id, list(state.get("group") or []), int(state.get("index", -1)), bool(state.get("visible", True)))


def _put_back_aspect(proj: Any, layer_id: str, aspect: str, value: Any) -> None:
    layer = proj.mapLayer(layer_id)
    if layer is None:
        return
    if aspect == "name":
        layer.setName(str(value))
    elif aspect == "style":
        doc = QDomDocument("qgis")
        doc.setContent(str(value))
        layer.importNamedStyle(doc, _STYLE_CATEGORIES)
        layer.triggerRepaint()
    elif aspect == "subset":
        layer.setSubsetString(str(value))
    elif aspect == "visible":
        node = proj.layerTreeRoot().findLayer(layer_id)
        if node is not None:
            node.setItemVisibilityChecked(bool(value))
    elif aspect == "crs":
        layer.setCrs(QgsCoordinateReferenceSystem.fromWkt(str(value)))
        layer.triggerRepaint()


def _remove_layout(proj: Any, name: str) -> None:
    lay = proj.layoutManager().layoutByName(name)
    if lay is not None:
        proj.layoutManager().removeLayout(lay)


def _put_back_layout(proj: Any, name: str, xml: str) -> None:
    _remove_layout(proj, name)
    doc = QDomDocument()
    doc.setContent(xml)
    lay = QgsPrintLayout(proj)
    if not lay.readXml(doc.documentElement(), doc, QgsReadWriteContext()):
        raise RuntimeError("QGIS could not read the layout back")
    lay.setName(name)
    proj.layoutManager().addLayout(lay)


class CheckpointManager:
    MAX_CHECKPOINTS = 12

    def __init__(self, root_dir: str | None = None) -> None:
        self._root: str = root_dir or os.path.join(tempfile.gettempdir(), f"q_copilot_ckpts_{os.getpid()}")
        os.makedirs(self._root, exist_ok=True)
        self._items: list[CheckpointRecord] = []

    def list_checkpoints(self) -> list[CheckpointRecord]:
        return list(reversed(self._items))

    def clear(self) -> None:
        """Forgets every checkpoint (another project was opened)."""
        while self._items:
            self._drop(self._items[-1].id)

    def cleanup(self) -> None:
        self._items.clear()
        if self._root:
            shutil.rmtree(self._root, ignore_errors=True)

    def _drop(self, checkpoint_id: str) -> None:
        for rec in [r for r in self._items if r.id == checkpoint_id]:
            self._items.remove(rec)
            folder = os.path.abspath(rec.folder)
            if folder.startswith(os.path.abspath(self._root) + os.sep):
                shutil.rmtree(folder, ignore_errors=True)

    def capture(self, label: str = "Before AI action") -> CheckpointRecord | None:
        """Writes down the project before the first change of an AI task."""
        stop_and_wait_canvas_rendering()
        cid = f"ckpt-{int(time.time() * 1000)}-{uuid.uuid4().hex[:8]}"
        folder = Path(self._root) / cid
        folder.mkdir(parents=True, exist_ok=True)
        try:
            before = _project_state(QgsProject.instance(), folder)
        except (RuntimeError, OSError) as exc:
            _LOG.warning("Q-Copilot could not prepare Undo for this task: %s", exc)
            shutil.rmtree(folder, ignore_errors=True)
            return None
        rec = CheckpointRecord(cid, str(label or "Before AI action")[:80], time.time(), str(folder), before)
        self._items.append(rec)
        while len(self._items) > self.MAX_CHECKPOINTS:
            self._drop(self._items[0].id)
        return rec

    def mark_end_of_run(self) -> None:
        """Writes down the project as the AI left it, so Undo can tell the AI's changes from later ones."""
        if self._items and self._items[-1].after is None:
            self._items[-1].after = _project_state(QgsProject.instance())

    def plan_undo(self) -> UndoPlan | None:
        """What Undo would put back for the last AI task, and what it leaves because it changed again later."""
        if not self._items:
            return None
        rec = self._items[-1]
        proj = QgsProject.instance()
        now = _project_state(proj)
        after = rec.after or now
        plan = UndoPlan(rec.id, rec.label)
        self._plan_layers(proj, plan, rec.before["layers"], after["layers"], now["layers"])
        self._plan_layouts(proj, plan, rec.before["layouts"], after["layouts"], now["layouts"])
        if after["crs"] != rec.before["crs"]:
            if now["crs"] == after["crs"]:
                crs = rec.before["crs"]
                plan.steps.append(UndoStep(f"Put back the project CRS ({rec.before['crs_label']})",
                                           lambda: proj.setCrs(QgsCoordinateReferenceSystem.fromWkt(crs))))
            else:
                plan.kept.append("The project CRS stays as you set it after the AI.")
        return plan

    @staticmethod
    def _plan_layers(proj: Any, plan: UndoPlan, before: dict, after: dict, now: dict) -> None:
        returning, changing, removing = [], [], []
        for lid, state in before.items():
            name = state["name"]
            if lid not in after:
                if lid not in now:
                    returning.append(UndoStep(f"Bring back the layer '{name}' that the AI removed",
                                              lambda lid=lid, s=state: _bring_back_layer(proj, lid, s)))
                continue
            changed = [a for a in _ASPECT_WORDS if after[lid][a] != state[a]]
            if changed and lid not in now:
                plan.kept.append(f"The layer '{name}' was removed after the AI finished, so it stays removed.")
                continue
            for aspect in changed:
                word = _ASPECT_WORDS[aspect]
                if now[lid][aspect] != after[lid][aspect]:
                    plan.kept.append(f"The {word} of '{now[lid]['name']}' stays as you set it after the AI.")
                    continue
                text = (f"Rename '{now[lid]['name']}' back to '{name}'" if aspect == "name"
                        else f"{'Show' if state['visible'] else 'Hide'} the layer '{name}' again" if aspect == "visible"
                        else f"Put back the {word} of '{name}'")
                changing.append(UndoStep(text, lambda lid=lid, a=aspect, v=state[aspect]: _put_back_aspect(proj, lid, a, v)))
        for lid, state in after.items():
            if lid in before or lid not in now:
                continue
            name = now[lid]["name"]
            layer = proj.mapLayer(lid)
            if layer is not None and layer.isEditable() and layer.isModified():
                plan.kept.append(f"The layer '{name}' that the AI added stays: it has unsaved edits.")
            elif any(now[lid][a] != state[a] for a in ("name", "style", "subset", "crs")):
                plan.kept.append(f"The layer '{name}' that the AI added stays: it was changed after the AI finished.")
            else:
                removing.append(UndoStep(f"Remove the layer '{name}' that the AI added",
                                         lambda lid=lid: _remove_layer(proj, lid)))
        plan.steps += returning + changing + removing

    @staticmethod
    def _plan_layouts(proj: Any, plan: UndoPlan, before: dict, after: dict, now: dict) -> None:
        for name, xml in after.items():
            if name in before or name not in now:
                continue
            if now[name] == xml:
                plan.steps.append(UndoStep(f"Remove the layout '{name}' that the AI made", lambda n=name: _remove_layout(proj, n)))
            else:
                plan.kept.append(f"The layout '{name}' that the AI made stays: it was changed after the AI finished.")
        for name, xml in before.items():
            if name not in after:
                if name not in now:
                    plan.steps.append(UndoStep(f"Bring back the layout '{name}' that the AI removed",
                                               lambda n=name, x=xml: _put_back_layout(proj, n, x)))
            elif after[name] != xml:
                if now.get(name) == after[name]:
                    plan.steps.append(UndoStep(f"Put back the layout '{name}'", lambda n=name, x=xml: _put_back_layout(proj, n, x)))
                elif name in now:
                    plan.kept.append(f"The layout '{name}' stays as you changed it after the AI.")

    def apply_undo(self, plan: UndoPlan) -> tuple[bool, str]:
        """Carries out a plan from `plan_undo`, then forgets that checkpoint."""
        stop_and_wait_canvas_rendering()
        failed: list[str] = []
        for step in plan.steps:
            try:
                step.apply()
            except Exception as exc:  # each step stands alone: one that fails must not stop the others
                _LOG.warning("Undo step failed (%s): %s", step.text, exc)
                failed.append(step.text)
        self._drop(plan.checkpoint_id)
        done = len(plan.steps) - len(failed)
        if failed:
            return False, f"Undo put back {done} of {len(plan.steps)} changes. Not done: " + "; ".join(failed)
        return True, f"Undo put back {done} change{'s' if done != 1 else ''} of the AI ({plan.label})."

    def discard(self, checkpoint_id: str) -> None:
        self._drop(checkpoint_id)
