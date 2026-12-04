"""Library Manager – shared text lists for FiestaBoard.

* Lists are maintained in the plugin settings (one entry per line,
  ``\\n`` inside an entry = paragraph break).
* Template variables: ``{{library_manager.random}}`` (from all lists) and
  ``{{library_manager.<id>}}`` (from one list).
* Scripts: ``GET /v1/plugins/library_manager/data`` → ``data.random`` / ``data.<id>``.
* Other plugins read ``<data>/library_manager/lists.json`` (see ``_write_lib``).
"""

from __future__ import annotations

import json
import logging
import os
import random
import re
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.paths import get_data_dir
from src.plugins.base import PluginBase, PluginResult

logger = logging.getLogger(__name__)

PLUGIN_ID = "library_manager"
ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
RESERVED_IDS = {"random", "random_list", "count"}
LIB_VERSION = 1


def lib_dir() -> Path:
    return get_data_dir() / PLUGIN_ID


def lists_path() -> Path:
    return lib_dir() / "lists.json"


def parse_entries(raw: Any) -> list[str]:
    """Text field → entries. Empty lines are dropped, ``\\n`` becomes a paragraph break."""
    if not isinstance(raw, str):
        return []
    out = []
    for line in raw.splitlines():
        line = line.strip()
        if line:
            out.append(line.replace("\\n", "\n"))
    return out


def parse_lists(config: dict[str, Any]) -> list[dict[str, Any]]:
    """Valid lists from the configuration (invalid ones are skipped)."""
    result = []
    seen: set[str] = set()
    for item in config.get("lists") or []:
        if not isinstance(item, dict):
            continue
        lid = str(item.get("id") or "").strip()
        if not ID_RE.match(lid) or lid in RESERVED_IDS or lid in seen:
            continue
        seen.add(lid)
        result.append(
            {
                "id": lid,
                "name": str(item.get("name") or lid).strip(),
                "entries": parse_entries(item.get("entries")),
            }
        )
    return result


def flat(text: str) -> str:
    """For template variables: paragraph breaks become spaces (one variable = one line)."""
    return " ".join(text.split("\n"))


class LibraryManagerPlugin(PluginBase):
    @property
    def plugin_id(self) -> str:
        return PLUGIN_ID

    # --- Random per request or cached -----------------------------------------

    @property
    def live_data(self) -> bool:
        return bool(self.config.get("reroll_each_fetch", True))

    # --- Configuration --------------------------------------------------------

    def validate_config(self, config: dict[str, Any]) -> list[str]:
        errors = list(super().validate_config(config) or [])
        seen: set[str] = set()
        for i, item in enumerate(config.get("lists") or [], start=1):
            if not isinstance(item, dict):
                errors.append(f"List {i}: invalid entry")
                continue
            lid = str(item.get("id") or "").strip()
            if not ID_RE.match(lid):
                errors.append(f"List {i}: ID '{lid}' is invalid (lowercase letters, digits, - and _)")
            elif lid in RESERVED_IDS:
                errors.append(f"List {i}: ID '{lid}' is reserved")
            elif lid in seen:
                errors.append(f"List {i}: ID '{lid}' is used twice")
            seen.add(lid)
        return errors

    def on_config_change(self, old_config: dict[str, Any], new_config: dict[str, Any]) -> None:
        super().on_config_change(old_config, new_config)
        self._write_lib(parse_lists(new_config))

    def _write_lib(self, lists: list[dict[str, Any]]) -> None:
        """Write a copy for other plugins (atomic)."""
        path = lists_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "version": LIB_VERSION,
                "updated": datetime.now(UTC).isoformat(timespec="seconds"),
                "lists": lists,
            }
            fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".lists-", suffix=".json")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
            os.replace(tmp, path)
        except OSError as exc:
            logger.error("%s: could not write %s: %s", PLUGIN_ID, path, exc)

    # --- Variables ------------------------------------------------------------

    def get_variables_schema(self) -> dict[str, Any]:
        schema = json.loads(json.dumps(super().get_variables_schema()))
        simple = schema.setdefault("simple", {})
        for lst in parse_lists(self.config):
            example = flat(lst["entries"][0]) if lst["entries"] else ""
            simple[lst["id"]] = {
                "description": f"Random entry from '{lst['name']}' ({len(lst['entries'])})",
                "type": "string",
                "example": example[:60],
            }
        return schema

    def fetch_data(self) -> PluginResult:
        lists = parse_lists(self.config)
        pool = [(lst["id"], e) for lst in lists for e in lst["entries"]]
        if not pool:
            return PluginResult(available=False, error="No lists with entries configured")

        source, entry = random.choice(pool)
        data: dict[str, Any] = {
            "random": flat(entry),
            "random_list": source,
            "count": len(pool),
        }
        for lst in lists:
            data[lst["id"]] = flat(random.choice(lst["entries"])) if lst["entries"] else ""
        return PluginResult(available=True, data=data)
