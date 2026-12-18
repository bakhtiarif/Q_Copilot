# SPDX-License-Identifier: GPL-2.0-or-later
"""API keys in the QGIS Authentication database, encrypted with the QGIS master password (`core/key_store.py`)."""
from __future__ import annotations

import logging
from typing import Any

_LOG = logging.getLogger("q_copilot")


def auth_manager() -> Any:
    try:
        from qgis.core import QgsApplication
    except ImportError:
        return None
    return QgsApplication.authManager()


def _usable() -> Any:
    am = auth_manager()
    return None if am is None or am.isDisabled() else am


def _setting(profile_id: str) -> str:
    return f"q_copilot/{profile_id}/api_key"


def store_key(profile_id: str, key: str) -> bool:
    """True when the key is now saved encrypted (QGIS asks for the master password if it was not entered yet)."""
    am = _usable()
    if am is None:
        return False
    try:
        return bool(am.storeAuthSetting(_setting(profile_id), str(key), True))
    except RuntimeError as exc:
        _LOG.debug("API key not stored in QGIS Authentication: %s", exc)
        return False


def read_key(profile_id: str) -> str:
    am = _usable()
    if am is None:
        return ""
    try:
        return str(am.authSetting(_setting(profile_id), "", True) or "").strip()
    except RuntimeError as exc:
        _LOG.debug("API key not read from QGIS Authentication: %s", exc)
        return ""


def forget_key(profile_id: str) -> None:
    am = _usable()
    if am is not None:
        try:
            am.removeAuthSetting(_setting(profile_id))
        except RuntimeError as exc:
            _LOG.debug("API key not removed from QGIS Authentication: %s", exc)
