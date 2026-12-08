"""Import / export of profiles and macros as a single Base64 string.

The payload is a small JSON document (macros + every referenced image encoded
as Base64 inside the JSON) that is zlib-compressed and Base64-encoded.  It can
be copied/pasted as one line or saved to a text file.
"""

import base64
import copy
import json
import os
import zlib
from typing import Any, Dict, List, Tuple

from .models import Macro, iter_image_paths
from .paths import (
    abs_path,
    profile_asset_dir,
    rel_path,
    sanitize_filename,
    unique_path,
)

PREFIX = "UMC1:"
FORMAT = "universal-macro-creator"
FORMAT_VERSION = 1


def _collect_images(macros: List[Macro]) -> Tuple[Dict[str, str], Dict[str, str]]:
    """Return (images key->b64, original path->key)."""
    images: Dict[str, str] = {}
    image_map: Dict[str, str] = {}
    for path in iter_image_paths(macros):
        source = abs_path(path)
        if not source or not os.path.exists(source):
            continue
        key = f"img{len(images) + 1}_{sanitize_filename(os.path.basename(source))}"
        try:
            with open(source, "rb") as fh:
                images[key] = base64.b64encode(fh.read()).decode("ascii")
        except OSError:
            continue
        image_map[path] = key
    return images, image_map


def build_payload(kind: str, name: str, macros: List[Macro]) -> Dict[str, Any]:
    images, image_map = _collect_images(macros)
    return {
        "format": FORMAT,
        "version": FORMAT_VERSION,
        "type": kind,  # "profile" or "macro"
        "name": name,
        "macros": [m.to_dict() for m in macros],
        "images": images,
        "image_map": image_map,
    }


def encode_payload(payload: Dict[str, Any]) -> str:
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return PREFIX + base64.b64encode(zlib.compress(raw, 9)).decode("ascii")


def export_profile_b64(profile) -> str:
    return encode_payload(build_payload("profile", profile.name, profile.macros))


def export_macro_b64(macro: Macro) -> str:
    return encode_payload(build_payload("macro", macro.name, [macro]))


def decode_import(text: str) -> Dict[str, Any]:
    """Decode an import string (Base64 with prefix, raw Base64, or raw JSON)."""
    text = (text or "").strip()
    if not text:
        raise ValueError("Empty import string.")

    if text.startswith(PREFIX):
        text = text[len(PREFIX):].strip()

    raw: bytes
    if text.startswith("{"):
        raw = text.encode("utf-8")
    else:
        data = base64.b64decode(text, validate=False)
        try:
            raw = zlib.decompress(data)
        except zlib.error:
            raw = data

    payload = json.loads(raw.decode("utf-8"))
    if payload.get("format") != FORMAT:
        raise ValueError("Not a Universal Macro Creator export.")
    if payload.get("type") not in ("profile", "macro"):
        raise ValueError("Unknown export type.")
    return payload


def materialize_macros(profile_name: str, payload: Dict[str, Any]) -> List[Macro]:
    """Write embedded images into the profile asset folder and build macros."""
    dest_dir = profile_asset_dir(profile_name)
    os.makedirs(dest_dir, exist_ok=True)

    key_to_path: Dict[str, str] = {}
    for key, b64 in payload.get("images", {}).items():
        try:
            data = base64.b64decode(b64)
        except Exception:
            continue
        target = unique_path(dest_dir, sanitize_filename(key))
        with open(target, "wb") as fh:
            fh.write(data)
        key_to_path[key] = rel_path(target)

    image_map = payload.get("image_map", {})
    macros: List[Macro] = []
    for raw_macro in payload.get("macros", []):
        data = copy.deepcopy(raw_macro)
        trigger = data.setdefault("trigger", {})
        original = trigger.get("template_path", "")
        key = image_map.get(original)
        if key and key in key_to_path:
            trigger["template_path"] = key_to_path[key]
        macros.append(Macro.from_dict(data))
    return macros


def unique_profile_name(base: str, existing: List[str]) -> str:
    base = (base or "Imported Profile").strip() or "Imported Profile"
    if base not in existing:
        return base
    i = 2
    while f"{base} ({i})" in existing:
        i += 1
    return f"{base} ({i})"


def unique_macro_name(base: str, existing: List[str]) -> str:
    base = (base or "Imported Macro").strip() or "Imported Macro"
    if base not in existing:
        return base
    i = 2
    while f"{base} ({i})" in existing:
        i += 1
    return f"{base} ({i})"
