# SPDX-License-Identifier: GPL-2.0-or-later
"""
Thread-Safe Isolated QgsSettings Persistence Store for Q-Copilot (`QCopilot/Agent`).

Thread-Safety Guarantee:
- Pre-warms an in-memory Python dictionary (`self._cache`) on the Main Qt Thread during initialization.
- Background Python threads read/write strictly through `self._cache` protected by `threading.RLock()`
  and NEVER invoke C++ `QgsSettings` (`QSettings` / `QConfFileSettingsPrivate::sync()`) off the Main Qt Thread.
"""

from __future__ import annotations

import logging

import json
import threading
from typing import Any

from . import key_store
from .compat import is_main_qt_thread
from .profiles import ProviderProfile, default_provider_profiles

_MEM_FALLBACK: dict[str, Any] = {}
_SETTINGS_LOCK = threading.RLock()


class SettingsStore:
    GROUP = "QCopilot/Agent"
    LEGACY_GROUP = "MCPQiu/Agent"

    def __init__(self) -> None:
        self._qgs = None
        if is_main_qt_thread():
            try:
                from qgis.core import QgsSettings
                self._qgs = QgsSettings()
                self._migrate_legacy_once()
                self._warm_cache_from_qgs()
            except Exception:
                self._qgs = None

    def _migrate_legacy_once(self) -> None:
        if self._qgs is None or not is_main_qt_thread():
            return
        flag_key = f"{self.GROUP}/_migrated_v1"
        if str(self._qgs.value(flag_key, "") or "") == "1":
            return
        self._qgs.beginGroup(self.LEGACY_GROUP)
        try:
            keys = list(self._qgs.allKeys())
        finally:
            self._qgs.endGroup()
        for k in keys:
            dst = f"{self.GROUP}/{k}"
            if not self._qgs.contains(dst):
                self._qgs.setValue(dst, self._qgs.value(f"{self.LEGACY_GROUP}/{k}"))
        self._qgs.setValue(flag_key, "1")

    def _warm_cache_from_qgs(self) -> None:
        if self._qgs is None or not is_main_qt_thread():
            return
        with _SETTINGS_LOCK:
            self._qgs.beginGroup(self.GROUP)
            try:
                keys = list(self._qgs.allKeys())
            finally:
                self._qgs.endGroup()
            for k in keys:
                full_k = f"{self.GROUP}/{k}"
                val = self._qgs.value(full_k, None)
                if val is not None:
                    _MEM_FALLBACK[full_k] = val

    def get(self, key: str, default: Any = "") -> Any:
        full_k = f"{self.GROUP}/{key}"
        with _SETTINGS_LOCK:
            if full_k in _MEM_FALLBACK:
                val = _MEM_FALLBACK[full_k]
                return default if val is None else val
            if self._qgs is not None and is_main_qt_thread():
                try:
                    val = self._qgs.value(full_k, default)
                    if val is not None:
                        _MEM_FALLBACK[full_k] = val
                        return val
                except Exception:
                    logging.getLogger("q_copilot").debug("Handled non-fatal fallback in %s:%d", __name__, 84)
            return default

    def set(self, key: str, value: Any) -> None:
        full_k = f"{self.GROUP}/{key}"
        with _SETTINGS_LOCK:
            _MEM_FALLBACK[full_k] = value
            if self._qgs is not None and is_main_qt_thread():
                try:
                    self._qgs.setValue(full_k, value)
                except Exception:
                    logging.getLogger("q_copilot").debug("Handled non-fatal fallback in %s:%d", __name__, 95)

    @property
    def provider_profiles(self) -> list[ProviderProfile]:
        raw = str(self.get("provider_profiles_json", "") or "").strip()
        if raw:
            try:
                items = json.loads(raw)
                if isinstance(items, list) and items:
                    out = [ProviderProfile.from_dict(x) for x in items if isinstance(x, dict)]
                    if out:
                        return out
            except ValueError:
                logging.getLogger("q_copilot").debug("Handled non-fatal fallback in %s:%d", __name__, 108)
        defaults = default_provider_profiles()
        self.save_provider_profiles(defaults)
        return defaults

    def save_provider_profiles(self, profiles: list[ProviderProfile]) -> list[str]:
        """Saves the profiles. Keys go encrypted to QGIS Authentication; the names of profiles whose key could only be
        kept as plain text in the QGIS settings (no QGIS Authentication) are returned so the user can be told."""
        rows, plain = [], []
        for prof in profiles:
            row = prof.to_dict()
            key = str(row.get("api_key") or "").strip()
            if key:
                if key_store.store_key(prof.id, key):
                    row["api_key"], row["key_stored"] = "", True
                else:
                    row["key_stored"] = False
                    plain.append(prof.name)
                    logging.getLogger("q_copilot").warning(
                        "The API key of '%s' could not be saved in QGIS Authentication, so it is kept unencrypted "
                        "in the QGIS settings.", prof.name)
            rows.append(row)
        self.set("provider_profiles_json", json.dumps(rows, ensure_ascii=False))
        return plain

    def profile_key(self, prof: ProviderProfile) -> str:
        """The API key of a profile, read from QGIS Authentication only now that it is needed. A key still kept as
        plain text from an older version is moved to the encrypted store on this first use."""
        if str(prof.api_key or "").strip():
            saved = next((p for p in self.provider_profiles if p.id == prof.id), None)
            if saved is not None and str(saved.api_key or "").strip():
                self.upsert_profile(saved)
            return str(prof.api_key).strip()
        return key_store.read_key(prof.id) if prof.key_stored else ""

    def ready_profile(self) -> ProviderProfile:
        """A copy of the active profile with its API key filled in, for one request."""
        prof = ProviderProfile.from_dict(self.active_profile().to_dict())
        prof.api_key = self.profile_key(prof)
        return prof

    @property
    def active_profile_id(self) -> str:
        cur = str(self.get("active_profile_id", "") or "").strip()
        profiles = self.provider_profiles
        if any(p.id == cur for p in profiles):
            return cur
        first_id = profiles[0].id if profiles else ""
        if first_id:
            self.set("active_profile_id", first_id)
        return first_id

    @active_profile_id.setter
    def active_profile_id(self, prof_id: str) -> None:
        self.set("active_profile_id", str(prof_id or "").strip())

    def active_profile(self) -> ProviderProfile:
        aid = self.active_profile_id
        for p in self.provider_profiles:
            if p.id == aid:
                return p
        return default_provider_profiles()[0]

    def upsert_profile(self, raw_or_prof: dict[str, Any] | ProviderProfile, *, set_active: bool = False) -> ProviderProfile:
        prof = raw_or_prof if isinstance(raw_or_prof, ProviderProfile) else ProviderProfile.from_dict(raw_or_prof)
        profiles = self.provider_profiles
        replaced = False
        for i, existing in enumerate(profiles):
            if existing.id == prof.id:
                profiles[i] = prof
                replaced = True
                break
        if not replaced:
            profiles.append(prof)
        self.save_provider_profiles(profiles)
        if set_active:
            self.active_profile_id = prof.id
        return prof

    def delete_profile(self, prof_id: str) -> bool:
        profiles = self.provider_profiles
        if len(profiles) <= 1:
            return False
        kept = [p for p in profiles if p.id != prof_id]
        if len(kept) == len(profiles):
            return False
        self.save_provider_profiles(kept)
        key_store.forget_key(prof_id)
        if self.active_profile_id == prof_id:
            self.active_profile_id = kept[0].id
        return True

    @property
    def permission_mode(self) -> str:
        val = str(self.get("permission_mode", "careful") or "careful").strip().lower()
        return val if val in ("ask", "careful", "autopilot") else "careful"

    @permission_mode.setter
    def permission_mode(self, mode: str) -> None:
        m = str(mode or "careful").strip().lower()
        self.set("permission_mode", m if m in ("ask", "careful", "autopilot") else "careful")

    @property
    def effort_level(self) -> str:
        val = str(self.get("effort_level", "medium") or "medium").strip().lower()
        return val if val in ("low", "medium", "high", "max") else "medium"

    @effort_level.setter
    def effort_level(self, level: str) -> None:
        lv = str(level or "medium").strip().lower()
        self.set("effort_level", lv if lv in ("low", "medium", "high", "max") else "medium")

    @property
    def panel_open(self) -> bool:
        """Whether the panel opens when QGIS starts: yes the first time, afterwards as the user last left it."""
        return str(self.get("panel_open", "") or "").strip().lower() not in ("0", "false", "no")

    @panel_open.setter
    def panel_open(self, value: bool) -> None:
        self.set("panel_open", "1" if value else "0")

    @property
    def custom_instructions(self) -> str:
        return str(self.get("custom_instructions", "") or "").strip()

    @custom_instructions.setter
    def custom_instructions(self, text: str) -> None:
        self.set("custom_instructions", str(text or "").strip())
