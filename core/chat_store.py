# SPDX-License-Identifier: GPL-2.0-or-later
"""Saved chats: the chats of each QGIS project, kept on this computer so they come back when the project is opened.

One JSON file per project under the QGIS profile folder (`q_copilot/chats/`). The file name is a hash of the
project path, so the folder does not reveal project names. Projects that were never saved share the key
`unsaved`. Images are never written: they are replaced by a short note."""
from __future__ import annotations

import copy
import hashlib
import json
import logging
import os
import re
import tempfile
from pathlib import Path
from typing import Any

_LOG = logging.getLogger("q_copilot")

UNSAVED = "unsaved"
MAX_CHATS = 60
MAX_HISTORY_CHARS = 1_500_000
IMAGE_NOTE = "[image not kept in the saved chat]"
_DATA_IMAGE_RE = re.compile(r"data:image/[a-zA-Z0-9.+-]+;base64,[A-Za-z0-9+/=\s]+")


def default_folder() -> Path:
    try:
        from qgis.core import QgsApplication

        base = QgsApplication.qgisSettingsDirPath()
    except ImportError:
        base = ""
    return Path(base or tempfile.gettempdir()) / "q_copilot" / "chats"


def strip_images(value: Any) -> Any:
    """A copy of a chat history without picture data (image blocks become a short text note)."""
    if isinstance(value, str):
        return _DATA_IMAGE_RE.sub(IMAGE_NOTE, value) if "base64," in value else value
    if isinstance(value, list):
        out = []
        for item in value:
            if isinstance(item, dict) and item.get("type") == "image_url":
                out.append({"type": "text", "text": IMAGE_NOTE})
            else:
                out.append(strip_images(item))
        return out
    if isinstance(value, dict):
        return {k: strip_images(v) for k, v in value.items()}
    return copy.deepcopy(value)


def trim_history(history: list[dict[str, Any]], limit: int = MAX_HISTORY_CHARS) -> list[dict[str, Any]]:
    """Drops the oldest turns of a very long history; it always restarts at a user message so no tool result
    is left without the call that asked for it."""
    hist = list(history)
    while hist and len(json.dumps(hist, ensure_ascii=False)) > limit:
        nxt = next((i for i in range(1, len(hist)) if hist[i].get("role") == "user"), None)
        if nxt is None:
            return []
        hist = hist[nxt:]
    return hist


class ChatStore:
    """Reads and writes the saved chats of one project at a time."""

    def __init__(self, folder: str | os.PathLike[str] | None = None) -> None:
        self._folder = Path(folder) if folder else default_folder()

    @staticmethod
    def project_key(project_path: str) -> str:
        path = str(project_path or "").strip()
        if not path:
            return UNSAVED
        norm = os.path.normcase(os.path.abspath(path))
        return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:32]

    def _file(self, key: str) -> Path:
        safe = re.sub(r"[^a-z0-9_-]", "", str(key).lower()) or UNSAVED
        return self._folder / f"{safe}.json"

    def load(self, key: str) -> list[dict[str, Any]]:
        path = self._file(key)
        if not path.is_file():
            return []
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            _LOG.debug("Saved chats in %s could not be read: %s", path, exc)
            return []
        chats = data.get("chats") if isinstance(data, dict) else None
        return [c for c in chats if isinstance(c, dict) and c.get("id")] if isinstance(chats, list) else []

    def save(self, key: str, chats: list[dict[str, Any]]) -> None:
        path = self._file(key)
        kept = [c for c in chats if c.get("transcript")][-MAX_CHATS:]
        try:
            if not kept:
                if path.exists():
                    path.unlink()
                return
            path.parent.mkdir(parents=True, exist_ok=True)
            body = json.dumps({"version": 1, "chats": kept}, ensure_ascii=False, indent=1)
            fd, tmp = tempfile.mkstemp(prefix=".chat-", suffix=".tmp", dir=str(path.parent))
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(body)
            os.replace(tmp, path)
        except OSError as exc:
            _LOG.warning("Q-Copilot could not save the chats of this project: %s", exc)
