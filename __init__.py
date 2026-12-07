"""Library Manager – shared lists, mappings and Pixelart for FiestaBoard.

* Lists: one entry per line (``\\n`` inside an entry = paragraph break).
* Mappings: one ``key = value`` per line (e.g. long name → short name).
* Pixelart: collections, one per device, each with one
  ``id;name;categories;[[codes…]]`` per line. The same ID may exist once per
  device; Preset Manager picks the variant for the board it renders on.
* A line that is only an ``http(s)://`` link imports a remote TXT file in the
  same format. Remote files are refreshed in the background. ``\\`` in front
  of a link keeps it as plain text.
* Template variables: ``{{library_manager.random}}`` and ``{{library_manager.<list id>}}``.
* Other plugins read ``<data>/library_manager/lists.json``, ``mappings.json``
  and ``pixelart.json``.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import random
import re
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.paths import get_data_dir
from src.plugins.base import Option, OptionsRequest, PluginBase, PluginResult

logger = logging.getLogger(__name__)

PLUGIN_ID = "library_manager"
ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
URL_RE = re.compile(r"^https?://\S+$", re.IGNORECASE)
RESERVED_IDS = {"random", "random_list", "count", "sources", "pixelart_count", "catalog"}
# Devices Pixelart collections support so far: device model id → (rows, cols).
# Fallback labels are used when FiestaBoard's device models cannot be read.
ART_DEVICES: dict[str, tuple[int, int]] = {
    "vestaboard_flagship": (6, 22),
    "vestaboard_note": (3, 15),
}
DEVICE_LABELS: dict[str, str] = {
    "vestaboard_flagship": "Vestaboard Flagship",
    "vestaboard_note": "Vestaboard Note",
}
DEVICE_OPTIONS_ID = "devices"
LIB_VERSION = 1

MAX_SOURCE_BYTES = 1024 * 1024
FETCH_TIMEOUT = 15
WORKER_TICK = 60  # seconds between staleness checks
DEFAULT_REFRESH_HOURS = 24

# ═════════════════════════════════════════════════════════════════════════════
# Messages
# ═════════════════════════════════════════════════════════════════════════════

MESSAGES: dict[str, dict[str, str]] = {
    "en": {
        "invalid_item": "{kind} {i}: invalid entry",
        "invalid_id": "{kind} {i}: ID '{id}' is invalid (lowercase letters, digits, - and _)",
        "reserved_id": "{kind} {i}: ID '{id}' is reserved",
        "duplicate_id": "{kind} {i}: ID '{id}' is used twice",
        "map_line": "Mapping '{id}', line {n}: expected 'key = value'",
        "map_empty_key": "Mapping '{id}', line {n}: key is empty",
        "map_duplicate": "Mapping '{id}', line {n}: key '{key}' is used twice",
        "no_entries": "Library is empty (no lists, mappings or Pixelart)",
        "list": "List",
        "mapping": "Mapping",
        "collection": "Pixelart collection",
        "random_from": "Random entry from '{name}' ({count})",
        "art_line": "Pixelart '{coll}', line {n}: expected 'id;name;categories;[[codes…]]'",
        "art_id": "Pixelart '{coll}', line {n}: ID '{id}' is invalid (lowercase letters, digits, - and _)",
        "art_dup": "Pixelart '{coll}', line {n}: ID '{id}' is used twice",
        "art_codes": "Pixelart '{coll}', ID '{id}': {problem}",
        "art_json": "codes are not a valid JSON array",
        "art_size": "size {rows}×{cols} does not fit the device ({erows}×{ecols})",
        "art_value": "only codes 0–71 are allowed",
        "art_device": "Pixelart collection {i}: device '{device}' is not supported (yet)",
        "art_device_dup": "Pixelart collection {i}: there is already a collection for {device}",
    },
    "de": {
        "invalid_item": "{kind} {i}: ungültiger Eintrag",
        "invalid_id": "{kind} {i}: ID „{id}“ ungültig (Kleinbuchstaben, Ziffern, - und _)",
        "reserved_id": "{kind} {i}: ID „{id}“ ist reserviert",
        "duplicate_id": "{kind} {i}: ID „{id}“ doppelt",
        "map_line": "Mapping „{id}“, Zeile {n}: erwartet „Schlüssel = Wert“",
        "map_empty_key": "Mapping „{id}“, Zeile {n}: Schlüssel ist leer",
        "map_duplicate": "Mapping „{id}“, Zeile {n}: Schlüssel „{key}“ doppelt",
        "no_entries": "Bibliothek ist leer (keine Listen, Mappings oder Pixelart)",
        "list": "Liste",
        "mapping": "Mapping",
        "collection": "Pixelart-Sammlung",
        "random_from": "Zufälliger Eintrag aus „{name}“ ({count})",
        "art_line": "Pixelart „{coll}“, Zeile {n}: erwartet „ID;Name;Kategorien;[[Codes…]]“",
        "art_id": "Pixelart „{coll}“, Zeile {n}: ID „{id}“ ungültig (Kleinbuchstaben, Ziffern, - und _)",
        "art_dup": "Pixelart „{coll}“, Zeile {n}: ID „{id}“ doppelt",
        "art_codes": "Pixelart „{coll}“, ID „{id}“: {problem}",
        "art_json": "Codes sind kein gültiges JSON-Array",
        "art_size": "Größe {rows}×{cols} passt nicht zum Gerät ({erows}×{ecols})",
        "art_value": "nur Codes 0–71 erlaubt",
        "art_device": "Pixelart-Sammlung {i}: Gerät „{device}“ wird (noch) nicht unterstützt",
        "art_device_dup": "Pixelart-Sammlung {i}: für {device} gibt es schon eine Sammlung",
    },
}


def tr(lang: str, msg_id: str, /, **params: Any) -> str:
    table = MESSAGES.get(lang) or MESSAGES["en"]
    return (table.get(msg_id) or MESSAGES["en"][msg_id]).format(**params)


def lang_of(config: dict[str, Any]) -> str:
    lang = str(config.get("language") or "en")
    return lang if lang in MESSAGES else "en"


# ═════════════════════════════════════════════════════════════════════════════
# Parsing
# ═════════════════════════════════════════════════════════════════════════════


def norm_key(key: str) -> str:
    """Mapping keys match case-insensitively and ignore surplus whitespace."""
    return " ".join(key.split()).casefold()


def split_block(raw: Any) -> tuple[list[tuple[int, str]], list[str]]:
    """Text field → (local lines with line number, source URLs).

    Empty lines are dropped. A line that is only a link is a source;
    ``\\`` in front of such a line keeps it as text.
    """
    lines: list[tuple[int, str]] = []
    urls: list[str] = []
    if not isinstance(raw, str):
        return lines, urls
    for n, line in enumerate(raw.splitlines(), start=1):
        line = line.strip()
        if not line:
            continue
        if URL_RE.match(line):
            if line not in urls:
                urls.append(line)
        elif line.startswith("\\") and URL_RE.match(line[1:]):
            lines.append((n, line[1:]))
        else:
            lines.append((n, line))
    return lines, urls


def list_entry(line: str) -> str:
    return line.replace("\\n", "\n")


def parse_mapping_line(line: str) -> tuple[str, str] | None:
    if "=" not in line:
        return None
    key, value = line.split("=", 1)
    return " ".join(key.split()), value.strip()


class ArtError(ValueError):
    """Invalid Pixelart line; msg_id/params for the configured language."""

    def __init__(self, msg_id: str, **params: Any):
        self.msg_id = msg_id
        self.params = params
        super().__init__(msg_id)


def parse_art_line(line: str, device: str) -> dict[str, Any]:
    """'id;name;cat1,cat2;[[codes…]]' for *device* → art dict. Raises ArtError."""
    parts = line.split(";", 3)
    if len(parts) != 4:
        raise ArtError("art_line")
    aid, name, cats, raw = (p.strip() for p in parts)
    if not ID_RE.match(aid):
        raise ArtError("art_id", id=aid)
    try:
        codes = json.loads(raw)
    except ValueError:
        raise ArtError("art_codes", id=aid, problem="art_json") from None
    if not isinstance(codes, list) or not codes or not all(isinstance(r, list) for r in codes):
        raise ArtError("art_codes", id=aid, problem="art_json")
    rows, cols = len(codes), len(codes[0])
    erows, ecols = ART_DEVICES[device]
    if (rows, cols) != (erows, ecols) or any(len(r) != cols for r in codes):
        raise ArtError("art_codes", id=aid, problem="art_size", rows=rows, cols=cols, erows=erows, ecols=ecols)
    if not all(isinstance(c, int) and not isinstance(c, bool) and 0 <= c <= 71 for r in codes for c in r):
        raise ArtError("art_codes", id=aid, problem="art_value")
    return {
        "id": aid,
        "name": name or aid,
        "categories": [c.strip().lower() for c in cats.split(",") if c.strip()],
        "device": device,
        "codes": codes,
    }


def art_error_text(lang: str, exc: ArtError, n: int, coll: str) -> str:
    params = dict(exc.params)
    if "problem" in params:
        problem = tr(lang, params.pop("problem"), **params)
        return tr(lang, "art_codes", coll=coll, id=params.get("id", ""), problem=problem)
    return tr(lang, exc.msg_id, n=n, coll=coll, **params)


def device_label(device: str) -> str:
    """Display name of a device model (FiestaBoard's own label if available)."""
    try:
        from src.fiestaui import builtin_device_models

        label = (builtin_device_models().get(device) or {}).get("label")
        if label:
            return str(label)
    except Exception:  # noqa: BLE001 – internal API, fall back to our own names
        pass
    return DEVICE_LABELS.get(device, device)


def installed_devices() -> list[str]:
    """Supported devices offered by the installed output plugins, or all supported ones as fallback."""
    found: list[str] = []
    try:
        from src.outputs.registry import output_registry

        registry = output_registry()
        for oid in registry.ids():
            definition = registry.get(oid)
            if definition is None:
                continue
            models = tuple(definition.offered_device_models) + tuple(definition.capabilities.device_models)
            found.extend(m for m in models if m in ART_DEVICES and m not in found)
    except Exception as exc:  # noqa: BLE001 – internal API, fall back to the built-in list
        logger.info("%s: could not read output plugins (%s), using built-in device list", PLUGIN_ID, exc)
    return [d for d in ART_DEVICES if d in found] or list(ART_DEVICES)


def art_collections(config: dict[str, Any]) -> list[dict[str, Any]]:
    """Valid Pixelart collections (supported device, first collection per device)."""
    result = []
    seen: set[str] = set()
    for item in config.get("pixelart_collections") or []:
        if not isinstance(item, dict):
            continue
        device = str(item.get("device") or "").strip()
        if device not in ART_DEVICES or device in seen:
            continue
        seen.add(device)
        lines, urls = split_block(item.get("entries"))
        name = str(item.get("name") or "").strip() or device_label(device)
        result.append({"device": device, "name": name, "lines": lines, "urls": urls})
    return result


def remote_lines(text: str) -> list[str]:
    """Remote TXT → non-empty lines; '#' starts a comment line."""
    out = []
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            out.append(line)
    return out


def valid_items(config: dict[str, Any], field: str) -> list[dict[str, Any]]:
    """Valid lists/mappings from the configuration (invalid ones are skipped)."""
    result = []
    seen: set[str] = set()
    for item in config.get(field) or []:
        if not isinstance(item, dict):
            continue
        iid = str(item.get("id") or "").strip()
        if not ID_RE.match(iid) or iid in RESERVED_IDS or iid in seen:
            continue
        seen.add(iid)
        lines, urls = split_block(item.get("entries"))
        result.append({"id": iid, "name": str(item.get("name") or iid).strip(), "lines": lines, "urls": urls})
    return result


def flat(text: str) -> str:
    """For template variables: paragraph breaks become spaces (one variable = one line)."""
    return " ".join(text.split("\n"))


# ═════════════════════════════════════════════════════════════════════════════
# Storage
# ═════════════════════════════════════════════════════════════════════════════


def lib_dir() -> Path:
    return get_data_dir() / PLUGIN_ID


def sources_dir() -> Path:
    return lib_dir() / "sources"


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.stem}-", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class SourceCache:
    """Remote TXT files cached on disk: <sha1>.txt + <sha1>.json (meta)."""

    @staticmethod
    def _base(url: str) -> Path:
        return sources_dir() / hashlib.sha1(url.encode("utf-8")).hexdigest()

    def meta(self, url: str) -> dict[str, Any]:
        try:
            return json.loads(self._base(url).with_suffix(".json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def text(self, url: str) -> str | None:
        try:
            return self._base(url).with_suffix(".txt").read_text(encoding="utf-8")
        except OSError:
            return None

    def is_stale(self, url: str, max_age: float) -> bool:
        checked = self.meta(url).get("checked_ts")
        return not isinstance(checked, (int, float)) or time.time() - checked >= max_age

    def refresh(self, url: str) -> bool:
        """Download *url*. Keeps the last good copy on failure. Returns True if content changed."""
        meta = self.meta(url)
        meta.update({"url": url, "checked": now_iso(), "checked_ts": time.time()})
        changed = False
        try:
            req = urllib.request.Request(url, headers={"User-Agent": f"FiestaBoard-{PLUGIN_ID}"})
            with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT) as resp:
                body = resp.read(MAX_SOURCE_BYTES + 1)
            if len(body) > MAX_SOURCE_BYTES:
                raise ValueError(f"larger than {MAX_SOURCE_BYTES // 1024} KB")
            text = body.decode("utf-8-sig")
            if text != self.text(url):
                base = self._base(url)
                base.parent.mkdir(parents=True, exist_ok=True)
                tmp = base.with_suffix(".tmp")
                tmp.write_text(text, encoding="utf-8")
                os.replace(tmp, base.with_suffix(".txt"))
                changed = True
            meta.update({"updated": now_iso() if changed else meta.get("updated", now_iso()), "error": None})
        except (urllib.error.URLError, OSError, ValueError, UnicodeDecodeError) as exc:
            reason = getattr(exc, "reason", None) or exc
            meta["error"] = str(reason)
            logger.warning("%s: could not load %s: %s", PLUGIN_ID, url, reason)
        try:
            write_json(self._base(url).with_suffix(".json"), meta)
        except OSError as exc:
            logger.error("%s: could not write source meta: %s", PLUGIN_ID, exc)
        return changed


# ═════════════════════════════════════════════════════════════════════════════
# Building the library
# ═════════════════════════════════════════════════════════════════════════════


def build_library(config: dict[str, Any], cache: SourceCache) -> dict[str, Any]:
    """Merge local and remote content. Returns lists, mappings and source status."""
    sources: list[dict[str, Any]] = []

    def source_status(kind: str, iid: str, url: str, entries: int, skipped: int = 0) -> None:
        meta = cache.meta(url)
        sources.append(
            {
                "kind": kind,
                "id": iid,
                "url": url,
                "entries": entries,
                "skipped": skipped,
                "updated": meta.get("updated"),
                "checked": meta.get("checked"),
                "error": meta.get("error") or (None if cache.text(url) is not None else "not loaded yet"),
            }
        )

    lists = []
    for item in valid_items(config, "lists"):
        entries: list[str] = []
        seen: set[str] = set()

        def add(entry: str) -> bool:
            if entry in seen:
                return False
            seen.add(entry)
            entries.append(entry)
            return True

        for _n, line in item["lines"]:
            add(list_entry(line))
        for url in item["urls"]:
            count = 0
            for line in remote_lines(cache.text(url) or ""):
                if URL_RE.match(line):
                    continue
                if line.startswith("\\") and URL_RE.match(line[1:]):
                    line = line[1:]
                if add(list_entry(line)):
                    count += 1
            source_status("list", item["id"], url, count)
        lists.append({"id": item["id"], "name": item["name"], "entries": entries})

    mappings = []
    for item in valid_items(config, "mappings"):
        pairs: list[list[str]] = []
        seen_keys: set[str] = set()
        for _n, line in item["lines"]:
            parsed = parse_mapping_line(line)
            if parsed and parsed[0] and norm_key(parsed[0]) not in seen_keys:
                seen_keys.add(norm_key(parsed[0]))
                pairs.append([parsed[0], parsed[1]])
        local_count = len(pairs)
        for url in item["urls"]:
            count = skipped = 0
            for line in remote_lines(cache.text(url) or ""):
                parsed = parse_mapping_line(line)
                if not parsed or not parsed[0]:
                    skipped += 1
                    continue
                if norm_key(parsed[0]) in seen_keys:
                    continue  # local entries and earlier sources win
                seen_keys.add(norm_key(parsed[0]))
                pairs.append([parsed[0], parsed[1]])
                count += 1
            source_status("mapping", item["id"], url, count, skipped)
        mappings.append({"id": item["id"], "name": item["name"], "local": local_count, "entries": pairs})

    arts: list[dict[str, Any]] = []
    for coll in art_collections(config):
        device = coll["device"]
        seen_arts: set[str] = set()  # IDs are unique per device

        def add_art(art: dict[str, Any], coll_name: str = coll["name"], seen: set[str] = seen_arts) -> bool:
            if art["id"] in seen:
                return False  # local lines and earlier sources win
            seen.add(art["id"])
            art["collection"] = coll_name
            arts.append(art)
            return True

        for _n, line in coll["lines"]:
            try:
                add_art(parse_art_line(line, device))
            except ArtError:
                continue
        for url in coll["urls"]:
            count = skipped = 0
            for line in remote_lines(cache.text(url) or ""):
                try:
                    art = parse_art_line(line, device)
                except ArtError:
                    skipped += 1
                    continue
                if add_art(art):
                    count += 1
            source_status("pixelart", device, url, count, skipped)

    return {"lists": lists, "mappings": mappings, "pixelart": arts, "sources": sources}


# ═════════════════════════════════════════════════════════════════════════════
# Plugin
# ═════════════════════════════════════════════════════════════════════════════


class LibraryManagerPlugin(PluginBase):
    def __init__(self, manifest: dict[str, Any]):
        super().__init__(manifest)
        self._cache = SourceCache()
        self._lib_lock = threading.Lock()
        self._library: dict[str, Any] = {"lists": [], "mappings": [], "pixelart": [], "sources": []}
        self._worker: threading.Thread | None = None
        self._stop = threading.Event()
        self._kick = threading.Event()

    @property
    def plugin_id(self) -> str:
        return PLUGIN_ID

    @property
    def live_data(self) -> bool:
        return bool(self.config.get("reroll_each_fetch", True))

    # --- Enabled state: start/stop the background refresh -------------------

    @property
    def enabled(self) -> bool:
        return PluginBase.enabled.fget(self)

    @enabled.setter
    def enabled(self, value: bool) -> None:
        PluginBase.enabled.fset(self, value)
        if value:
            self._ensure_worker()

    def cleanup(self) -> None:
        self._stop.set()
        self._kick.set()
        super().cleanup()

    # --- Configuration --------------------------------------------------------

    def validate_config(self, config: dict[str, Any]) -> list[str]:
        errors = list(super().validate_config(config) or [])
        lang = lang_of(config)
        for field, kind_key in (("lists", "list"), ("mappings", "mapping")):
            kind = tr(lang, kind_key)
            seen: set[str] = set()
            for i, item in enumerate(config.get(field) or [], start=1):
                if not isinstance(item, dict):
                    errors.append(tr(lang, "invalid_item", kind=kind, i=i))
                    continue
                iid = str(item.get("id") or "").strip()
                if not ID_RE.match(iid):
                    errors.append(tr(lang, "invalid_id", kind=kind, i=i, id=iid))
                elif iid in RESERVED_IDS:
                    errors.append(tr(lang, "reserved_id", kind=kind, i=i, id=iid))
                elif iid in seen:
                    errors.append(tr(lang, "duplicate_id", kind=kind, i=i, id=iid))
                seen.add(iid)
                if field == "mappings":
                    errors.extend(self._validate_mapping_lines(lang, iid, item.get("entries")))
        devices: set[str] = set()
        for i, item in enumerate(config.get("pixelart_collections") or [], start=1):
            if not isinstance(item, dict):
                errors.append(tr(lang, "invalid_item", kind=tr(lang, "collection"), i=i))
                continue
            device = str(item.get("device") or "").strip()
            if device not in ART_DEVICES:
                errors.append(tr(lang, "art_device", i=i, device=device))
                continue
            if device in devices:
                errors.append(tr(lang, "art_device_dup", i=i, device=device_label(device)))
                continue
            devices.add(device)
            coll = str(item.get("name") or "").strip() or device_label(device)
            errors.extend(self._validate_art_lines(lang, item.get("entries"), device, coll))
        return errors

    @staticmethod
    def _validate_art_lines(lang: str, raw: Any, device: str, coll: str) -> list[str]:
        errors = []
        ids: set[str] = set()
        lines, _urls = split_block(raw)
        for n, line in lines:
            try:
                art = parse_art_line(line, device)
            except ArtError as exc:
                errors.append(art_error_text(lang, exc, n, coll))
                continue
            if art["id"] in ids:
                errors.append(tr(lang, "art_dup", coll=coll, n=n, id=art["id"]))
            ids.add(art["id"])
        return errors

    # --- Device picker ----------------------------------------------------------

    def get_options(self, request: OptionsRequest) -> list[Option]:
        if request.options_id != DEVICE_OPTIONS_ID:
            raise NotImplementedError(request.options_id)
        return [Option(value=d, label=device_label(d)) for d in installed_devices()]

    @staticmethod
    def _validate_mapping_lines(lang: str, iid: str, raw: Any) -> list[str]:
        errors = []
        keys: set[str] = set()
        lines, _urls = split_block(raw)
        for n, line in lines:
            parsed = parse_mapping_line(line)
            if parsed is None:
                errors.append(tr(lang, "map_line", id=iid, n=n))
            elif not parsed[0]:
                errors.append(tr(lang, "map_empty_key", id=iid, n=n))
            elif norm_key(parsed[0]) in keys:
                errors.append(tr(lang, "map_duplicate", id=iid, n=n, key=parsed[0]))
            else:
                keys.add(norm_key(parsed[0]))
        return errors

    def on_config_change(self, old_config: dict[str, Any], new_config: dict[str, Any]) -> None:
        super().on_config_change(old_config, new_config)
        self._rebuild(new_config)
        self._ensure_worker()
        self._kick.set()  # load new or changed sources right away

    def _urls(self, config: dict[str, Any]) -> list[str]:
        urls: list[str] = []
        for field in ("lists", "mappings"):
            for item in valid_items(config, field):
                urls.extend(u for u in item["urls"] if u not in urls)
        for coll in art_collections(config):
            urls.extend(u for u in coll["urls"] if u not in urls)
        return urls

    def _rebuild(self, config: dict[str, Any] | None = None) -> None:
        """Merge everything and write lists.json / mappings.json / pixelart.json for other plugins."""
        library = build_library(config if config is not None else self.config, self._cache)
        with self._lib_lock:
            self._library = library
        stamp = now_iso()
        try:
            write_json(lib_dir() / "lists.json", {"version": LIB_VERSION, "updated": stamp, "lists": library["lists"]})
            write_json(
                lib_dir() / "mappings.json",
                {"version": LIB_VERSION, "updated": stamp, "mappings": library["mappings"]},
            )
            write_json(
                lib_dir() / "pixelart.json",
                {"version": LIB_VERSION, "updated": stamp, "pixelart": library["pixelart"]},
            )
        except OSError as exc:
            logger.error("%s: could not write library files: %s", PLUGIN_ID, exc)

    # --- Background refresh -----------------------------------------------------

    def _ensure_worker(self) -> None:
        if self._worker is not None and self._worker.is_alive() and not self._stop.is_set():
            return
        self._stop = threading.Event()
        self._kick = threading.Event()
        self._worker = threading.Thread(target=self._run, name=f"{PLUGIN_ID}-sources", daemon=True)
        self._worker.start()

    def _run(self) -> None:
        stop, kick = self._stop, self._kick
        first = True
        while not stop.is_set():
            try:
                hours = int(self.config.get("source_refresh_hours") or DEFAULT_REFRESH_HOURS)
            except (TypeError, ValueError):
                hours = DEFAULT_REFRESH_HOURS
            max_age = max(1, hours) * 3600
            changed = False
            for url in self._urls(self.config):
                if stop.is_set():
                    return
                meta = self._cache.meta(url)
                never_loaded = not meta
                # failed downloads are retried hourly instead of waiting a full interval
                age = min(max_age, 3600) if meta.get("error") else max_age
                if never_loaded or self._cache.is_stale(url, age):
                    self._cache.refresh(url)
                    changed = True  # content or status (checked/error) changed
            if changed or first:
                self._rebuild()
                self.clear_cache()
            first = False
            kick.wait(WORKER_TICK)
            kick.clear()

    # --- Variables ------------------------------------------------------------

    def _lists(self) -> list[dict[str, Any]]:
        with self._lib_lock:
            lists = self._library["lists"]
        if not lists and valid_items(self.config, "lists"):
            self._rebuild()
            with self._lib_lock:
                lists = self._library["lists"]
        return lists

    def get_variables_schema(self) -> dict[str, Any]:
        schema = json.loads(json.dumps(super().get_variables_schema()))
        simple = schema.setdefault("simple", {})
        lang = lang_of(self.config)
        for lst in self._lists():
            example = flat(lst["entries"][0]) if lst["entries"] else ""
            simple[lst["id"]] = {
                "description": tr(lang, "random_from", name=lst["name"], count=len(lst["entries"])),
                "type": "string",
                "example": example[:60],
            }
        return schema

    def fetch_data(self) -> PluginResult:
        self._ensure_worker()
        lists = self._lists()
        with self._lib_lock:
            sources = list(self._library["sources"])
            art_count = len(self._library["pixelart"])
        pool = [(lst["id"], e) for lst in lists for e in lst["entries"]]
        with self._lib_lock:
            has_other = bool(self._library["mappings"] or self._library["pixelart"] or sources)
        if not pool and not has_other:
            return PluginResult(available=False, error=tr(lang_of(self.config), "no_entries"))

        source, entry = random.choice(pool) if pool else ("", "")
        data: dict[str, Any] = {
            "random": flat(entry),
            "random_list": source,
            "count": len(pool),
            "pixelart_count": art_count,
            "sources": sources,
        }
        for lst in lists:
            data[lst["id"]] = flat(random.choice(lst["entries"])) if lst["entries"] else ""
        data["catalog"] = self._catalog(lists)
        return PluginResult(available=True, data=data)

    def _catalog(self, lists: list[dict[str, Any]]) -> dict[str, Any]:
        """Everything the library holds, for clients outside FiestaBoard (e.g. the Homey app).

        Lists with their entries, mappings with their key/value pairs (keys match via
        ``norm_key``) and the Pixelart index without codes.
        """
        with self._lib_lock:
            mappings = list(self._library["mappings"])
            arts = list(self._library["pixelart"])
        return {
            "lists": [{"id": x["id"], "name": x["name"], "entries": list(x["entries"])} for x in lists],
            "mappings": [{"id": m["id"], "name": m["name"], "entries": [list(p) for p in m["entries"]]} for m in mappings],
            "pixelart": [
                {
                    "id": a["id"],
                    "name": a.get("name") or a["id"],
                    "categories": list(a.get("categories") or []),
                    "device": a.get("device"),
                    "collection": a.get("collection"),
                }
                for a in arts
            ],
        }
