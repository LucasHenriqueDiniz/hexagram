#!/usr/bin/env python3
"""Stamp an icon from an .excalidrawlib library into an Excalidraw scene.

    icons.py list [filter]                          available names
    icons.py stamp <name> [--x N] [--y N] [--scale S]

`stamp` prints a JSON array of elements, ready to go into the scene's `elements`.
Each comes out with a fresh id, `seed` and `versionNonce`, and WITHOUT `index`:
Excalidraw assigns valid order keys itself, and a hand-rolled sequence dies at the
tenth element (see SKILL.md, the z-order section).

Library: every `*.excalidrawlib` in ~/Vault/Excalidraw/Libraries by default.
Point it elsewhere with --lib or EXCALIDRAW_LIB_DIR.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import random
import string
import sys

LIB_DIR = os.environ.get(
    "EXCALIDRAW_LIB_DIR", os.path.expanduser("~/Vault/Excalidraw/Libraries")
)

# Fields that point at another element and must be remapped along with the ids.
ID_FIELDS = ("containerId", "frameId")


def _new_id() -> str:
    alphabet = string.ascii_letters + string.digits + "_-"
    return "".join(random.choices(alphabet, k=22))


def _seed() -> int:
    return random.randint(1, 2**31 - 1)


def load(lib: str | None) -> list[dict]:
    paths = [lib] if lib else sorted(glob.glob(os.path.join(LIB_DIR, "*.excalidrawlib")))
    if not paths:
        sys.exit(f"no library in {LIB_DIR} (use --lib or EXCALIDRAW_LIB_DIR)")
    items = []
    for path in paths:
        with open(path) as fh:
            data = json.load(fh)
        for item in data.get("libraryItems") or data.get("library") or []:
            if isinstance(item, list):  # v1 format: the item is the element list itself
                item = {"name": "(unnamed)", "elements": item}
            item["_lib"] = os.path.basename(path)
            items.append(item)
    return items


def find(items: list[dict], name: str) -> dict:
    target = name.strip().lower()
    exact = [i for i in items if (i.get("name") or "").strip().lower() == target]
    if exact:
        return exact[0]
    partial = [i for i in items if target in (i.get("name") or "").lower()]
    if len(partial) == 1:
        return partial[0]
    if not partial:
        sys.exit(f"no icon '{name}'. Run: icons.py list {name.split()[0]}")
    names = ", ".join(sorted(i.get("name", "?") for i in partial)[:12])
    sys.exit(f"'{name}' is ambiguous between: {names}")


def stamp(item: dict, x: float, y: float, scale: float) -> list[dict]:
    originals = [dict(e) for e in item["elements"]]

    # Top-left corner of the set, so the icon lands exactly at (x, y).
    min_x = min(e.get("x", 0) for e in originals)
    min_y = min(e.get("y", 0) for e in originals)

    ids: dict[str, str] = {e["id"]: _new_id() for e in originals if "id" in e}
    groups: dict[str, str] = {}

    out = []
    for e in originals:
        new = dict(e)
        new["id"] = ids.get(e.get("id"), _new_id())
        new["x"] = (e.get("x", 0) - min_x) * scale + x
        new["y"] = (e.get("y", 0) - min_y) * scale + y
        for field in ("width", "height"):
            if field in new and isinstance(new[field], (int, float)):
                new[field] *= scale
        if isinstance(new.get("points"), list):
            new["points"] = [[p[0] * scale, p[1] * scale] for p in new["points"]]
        if isinstance(new.get("fontSize"), (int, float)):
            new["fontSize"] *= scale

        new["groupIds"] = [groups.setdefault(g, _new_id()) for g in e.get("groupIds", [])]
        for field in ID_FIELDS:
            if new.get(field):
                new[field] = ids.get(new[field], new[field])
        if isinstance(new.get("boundElements"), list):
            new["boundElements"] = [
                {**b, "id": ids.get(b.get("id"), b.get("id"))}
                for b in new["boundElements"]
                if isinstance(b, dict)
            ]

        new["seed"] = _seed()
        new["versionNonce"] = _seed()
        new.pop("index", None)  # Excalidraw assigns it; a hand-rolled sequence breaks
        new["updated"] = 1
        out.append(new)

    # Shapes before arrows: the array order is what decides z-order.
    out.sort(key=lambda e: e.get("type") == "arrow")
    return out


def main() -> None:
    p = argparse.ArgumentParser(add_help=True)
    sub = p.add_subparsers(dest="cmd", required=True)

    pl = sub.add_parser("list", help="list the available names")
    pl.add_argument("filter", nargs="?", default="")
    pl.add_argument("--lib")

    ps = sub.add_parser("stamp", help="print the elements of one icon")
    ps.add_argument("name")
    ps.add_argument("--x", type=float, default=0.0)
    ps.add_argument("--y", type=float, default=0.0)
    ps.add_argument("--scale", type=float, default=1.0)
    ps.add_argument("--lib")

    a = p.parse_args()
    items = load(a.lib)

    if a.cmd == "list":
        target = a.filter.lower()
        names = sorted(
            {i.get("name", "(unnamed)") for i in items if target in (i.get("name") or "").lower()}
        )
        print("\n".join(names), flush=True)
        print(f"\n{len(names)} of {len(items)} items", file=sys.stderr)
        return

    item = find(items, a.name)
    els = stamp(item, a.x, a.y, a.scale)
    print(json.dumps(els, ensure_ascii=False, indent=2))
    width = max(e["x"] + e.get("width", 0) for e in els) - a.x
    height = max(e["y"] + e.get("height", 0) for e in els) - a.y
    print(
        f"{item.get('name')} ({item['_lib']}): {len(els)} elements, "
        f"{width:.0f}x{height:.0f} at ({a.x:.0f}, {a.y:.0f})",
        file=sys.stderr,
    )


if __name__ == "__main__":
    main()
