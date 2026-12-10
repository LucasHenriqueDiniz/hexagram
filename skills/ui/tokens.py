#!/usr/bin/env python3
"""Writes ui-tokens.css from the app's own palette, so a mockup is judged in colours the app has.

    tokens.py -o docs/ui/slice-03-onboarding/ui-tokens.css             # finds the palette file
    tokens.py constants/theme.ts -o docs/ui/slice-03-onboarding/ui-tokens.css

Two kinds of source:

  a stylesheet (.css)   every custom property under `:root`, `html` or Tailwind's
                        `@theme` is light; under `.dark`, `[data-theme="dark"]` or
                        `@media (prefers-color-scheme: dark)` it is dark.
  a theme module        (.ts, .tsx, .js) the object literals whose name says light
                        or dark, at any depth. `textMuted: "#63637E"` becomes
                        `--text-muted`, a nested object prefixes its keys, an array
                        of colours is numbered, and `...lightColors` is followed.
                        Objects named radius or spacing become px values.

Without a source it walks the repo for both kinds and takes the file with the
most colours, saying which one and what else it saw. The output carries
`--ui-tokens-source`, which the gate reads to tell a page whose tokens loaded
from one that fell back to its own defaults.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from collections import OrderedDict

COLOUR = re.compile(
    r"^\s*(#[0-9a-fA-F]{3,8}|(?:rgba?|hsla?|oklch|oklab|lab|lch|hwb|color)\(.*\)|transparent|white|black)\s*$"
)
DARK_SELECTOR = re.compile(r"\.dark\b|\[data-(?:theme|mode|color-scheme)=[\"']?dark|prefers-color-scheme:\s*dark|\.theme-dark\b")
LIGHT_SELECTOR = re.compile(
    r"^(?::root|html|:host|@theme\b|\.light\b|\.theme-light\b|\[data-(?:theme|mode|color-scheme)=[\"']?light"
    r"|@media\s*\(prefers-color-scheme:\s*light\)|@layer\b|@supports\b)"
)
SCALES = {"radius": "radius", "radii": "radius", "spacing": "spacing", "space": "spacing"}
SKIP_DIRS = {
    "node_modules", ".git", "dist", "build", "build-out", "web-build", ".expo", ".claude", "ios",
    "android", ".next", ".output", ".svelte-kit", ".astro", ".turbo", ".cache", "coverage", "vendor",
}
MODULE_HINT = re.compile(r"theme|token|colou?r|palette", re.I)
MAX_DEPTH = 5


def kebab(name: str) -> str:
    return re.sub(r"(?<=[a-z0-9])([A-Z])", r"-\1", name).replace("_", "-").lower()


def is_colour(value) -> bool:
    return isinstance(value, str) and bool(COLOUR.match(value))


# ------------------------------------------------------------------ stylesheets


def parse_css(text: str) -> tuple[OrderedDict, OrderedDict]:
    """Custom properties by theme. Later declarations win, as they do in the cascade."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    light, dark = OrderedDict(), OrderedDict()
    stack: list[str] = []
    start = 0
    for i, ch in enumerate(text):
        if ch == "{":
            stack.append(text[start:i].strip())
            start = i + 1
        elif ch in ";}":
            declaration = text[start:i].strip()
            match = re.match(r"^(--[\w-]+)\s*:\s*(.+)$", declaration, re.S)
            if match and stack and _balanced(match.group(2)):
                theme = _css_theme(stack)
                if theme == "dark":
                    dark[match.group(1)] = " ".join(match.group(2).split())
                elif theme == "light":
                    light[match.group(1)] = " ".join(match.group(2).split())
            if ch == "}" and stack:
                stack.pop()
            start = i + 1
    return light, dark


def _balanced(value: str) -> bool:
    """A data URI's `;` ends the declaration early; copying the half would break the rest of the file."""
    return value.count('"') % 2 == 0 and value.count("'") % 2 == 0 and value.count("(") == value.count(")")


def _css_theme(stack: list[str]) -> str | None:
    if any(DARK_SELECTOR.search(prelude) for prelude in stack):
        return "dark"
    if all(LIGHT_SELECTOR.match(prelude) for prelude in stack):
        return "light"
    return None


# ---------------------------------------------------------------- theme modules

TOKEN = re.compile(
    r"""(?P<space>\s+)|(?P<comment>//[^\n]*|/\*.*?\*/)|(?P<string>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`)"""
    r"""|(?P<number>-?\d+(?:\.\d+)?)|(?P<spread>\.\.\.)|(?P<name>[A-Za-z_$][\w$]*)|(?P<punct>.)""",
    re.S,
)


def _lex(text: str) -> list[tuple[str, str]]:
    tokens = []
    for match in TOKEN.finditer(text):
        kind = match.lastgroup
        if kind in ("space", "comment"):
            continue
        value = match.group()
        if kind == "string":
            value = value[1:-1]
        tokens.append((kind, value))
    return tokens


class _Module:
    """Just enough of a JS/TS parser to read object literals of literals."""

    def __init__(self, text: str):
        self.tokens = _lex(text)
        self.objects: OrderedDict = OrderedDict()

    def parse(self) -> OrderedDict:
        i = 0
        while i < len(self.tokens):
            kind, value = self.tokens[i]
            # `as const` ends a literal; only `const <name>` starts a declaration.
            if kind == "name" and value in ("const", "let", "var") and i + 1 < len(self.tokens) \
                    and self.tokens[i + 1][0] == "name":
                name = self.tokens[i + 1][1]
                i = self._skip_to_assignment(i + 2)
                if i < len(self.tokens) and self.tokens[i][1] == "{":
                    node, i = self._object(i)
                    self.objects[name] = node
                    continue
            i += 1
        return self.objects

    def _skip_to_assignment(self, i: int) -> int:
        depth = 0
        while i < len(self.tokens):
            value = self.tokens[i][1]
            if value in "([{<" and self.tokens[i][0] == "punct":
                depth += 1
            elif value in ")]}>" and self.tokens[i][0] == "punct":
                depth -= 1
            elif depth <= 0 and value in ("=", ";"):
                return i + 1 if value == "=" else len(self.tokens)
            i += 1
        return i

    def _object(self, i: int) -> tuple[OrderedDict, int]:
        node: OrderedDict = OrderedDict()
        i += 1
        while i < len(self.tokens) and self.tokens[i][1] != "}":
            kind, value = self.tokens[i]
            if kind == "spread":
                source = self.objects.get(self.tokens[i + 1][1]) if i + 1 < len(self.tokens) else None
                if isinstance(source, OrderedDict):
                    node.update(source)
                i = self._skip_value(i + 1)
            elif kind in ("name", "string", "number") and i + 1 < len(self.tokens) and self.tokens[i + 1][1] == ":":
                i += 2
                if i < len(self.tokens) and self.tokens[i][1] == "{":
                    node[value], i = self._object(i)
                elif i < len(self.tokens) and self.tokens[i][1] == "[":
                    node[value], i = self._array(i)
                elif i < len(self.tokens) and self.tokens[i][0] in ("string", "number") and self._literal_ends(i + 1):
                    literal = self.tokens[i]
                    node[value] = float(literal[1]) if literal[0] == "number" else literal[1]
                    i = self._skip_value(i + 1)
                else:
                    i = self._skip_value(i)
            else:
                i = self._skip_value(i)
            if i < len(self.tokens) and self.tokens[i][1] == ",":
                i += 1
        return node, i + 1

    def _array(self, i: int) -> tuple[list, int]:
        items, depth = [], 0
        while i < len(self.tokens):
            kind, value = self.tokens[i]
            if kind == "punct" and value in "[{(":
                depth += 1
            elif kind == "punct" and value in "]})":
                depth -= 1
                if depth == 0:
                    return items, i + 1
            elif kind == "string" and depth == 1:
                items.append(value)
            i += 1
        return items, i

    def _literal_ends(self, i: int) -> bool:
        """`"#fff",`, `"#fff" }` and `"#fff" as const,` are literals; `"#fff" + suffix` is not."""
        return i >= len(self.tokens) or self.tokens[i][1] in (",", "}", "as")

    def _skip_value(self, i: int) -> int:
        depth = 0
        while i < len(self.tokens):
            kind, value = self.tokens[i]
            if kind == "punct" and value in "([{":
                depth += 1
            elif kind == "punct" and value in ")]}":
                if depth == 0:
                    return i
                depth -= 1
            elif depth == 0 and value == ",":
                return i
            i += 1
        return i


def _flatten(node, prefix: tuple = ()) -> list[tuple[tuple, object]]:
    leaves = []
    for key, value in node.items():
        path = prefix + (str(key),)
        if isinstance(value, OrderedDict):
            leaves.extend(_flatten(value, path))
        elif isinstance(value, list):
            leaves.extend((path + (str(n),), item) for n, item in enumerate(value, 1))
        else:
            leaves.append((path, value))
    return leaves


def _named_nodes(objects: OrderedDict) -> list[tuple[str, OrderedDict]]:
    found = []

    def walk(name, node):
        found.append((name, node))
        for key, value in node.items():
            if isinstance(value, OrderedDict):
                walk(str(key), value)

    for name, node in objects.items():
        walk(name, node)
    return found


def _pick(nodes, word: str, other: str, chosen: str | None):
    if chosen:
        matches = [node for name, node in nodes if name == chosen]
    else:
        matches = [node for name, node in nodes if word in name.lower() and other not in name.lower()]
    scored = [(sum(1 for _, v in _flatten(node) if is_colour(v)), node) for node in matches]
    scored = [pair for pair in scored if pair[0]]
    return max(scored, key=lambda pair: pair[0])[1] if scored else None


def parse_module(text: str, light_name: str | None = None, dark_name: str | None = None) -> tuple[OrderedDict, OrderedDict]:
    nodes = _named_nodes(_Module(text).parse())
    themes = []
    for word, other, chosen in (("light", "dark", light_name), ("dark", "light", dark_name)):
        node = _pick(nodes, word, other, chosen)
        tokens = OrderedDict()
        for path, value in _flatten(node) if node else []:
            if is_colour(value):
                tokens["--" + "-".join(kebab(part) for part in path)] = value
        themes.append(tokens)
    light, dark = themes
    for name, node in nodes:
        scale = SCALES.get(name.lower())
        if not scale:
            continue
        for path, value in _flatten(node):
            if isinstance(value, float):
                light["--" + "-".join([scale] + [kebab(part) for part in path])] = f"{value:g}px"
    return light, dark


# ------------------------------------------------------------------ the output


def read_palette(path: str, light_name: str | None = None, dark_name: str | None = None):
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    if path.endswith(".css"):
        return parse_css(text)
    return parse_module(text, light_name, dark_name)


def render(source: str, light: OrderedDict, dark: OrderedDict) -> str:
    def block(selector, tokens, indent="  "):
        lines = [f"{selector} {{"] + [f"{indent}{name}: {value};" for name, value in tokens.items()]
        return "\n".join(lines) + "\n}\n"

    head = OrderedDict([("--ui-tokens-source", f'"{source}"'), ("color-scheme", "light dark")])
    head.update(light)
    out = [f"/* Generated by hexagram skills/ui/tokens.py from {source}. Run it again rather than editing. */\n",
           block(":root", head)]
    if dark:
        media = block(':root:not([data-theme="light"])', dark).replace("\n", "\n  ").rstrip() + "\n"
        out.append("@media (prefers-color-scheme: dark) {\n  " + media + "}\n")
        out.append(block(':root[data-theme="dark"]', dark))
    return "\n".join(out)


def candidates(root: str) -> list[tuple[int, str]]:
    found = []
    base_depth = root.rstrip(os.sep).count(os.sep)
    for directory, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
        if directory.count(os.sep) - base_depth >= MAX_DEPTH:
            dirs[:] = []
        for name in sorted(files):
            is_css = name.endswith(".css") and not name.endswith(".min.css") and name != "ui-tokens.css"
            is_module = name.endswith((".ts", ".tsx", ".js", ".mjs")) and MODULE_HINT.search(name)
            if not (is_css or is_module) or name.endswith(".d.ts"):
                continue
            path = os.path.join(directory, name)
            try:
                light, dark = read_palette(path)
            except (OSError, UnicodeDecodeError):
                continue
            colours = sum(1 for value in list(light.values()) + list(dark.values()) if is_colour(value))
            if colours:
                found.append((colours, os.path.relpath(path, root)))
    return sorted(found, key=lambda pair: (-pair[0], pair[1]))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("source", nargs="?", help="the stylesheet or theme module; found when omitted")
    parser.add_argument("-o", "--output", default="-", help="file to write; - for stdout (default)")
    parser.add_argument("--light", help="name of the light palette object, when the name does not say light")
    parser.add_argument("--dark", help="name of the dark palette object")
    parser.add_argument("--root", default=".", help="where to look when no source is given")
    args = parser.parse_args(argv)

    source = args.source
    if not source:
        found = candidates(args.root)
        if not found:
            print("tokens: no stylesheet or theme module with colours under " + args.root, file=sys.stderr)
            return 1
        source = os.path.join(args.root, found[0][1]) if args.root != "." else found[0][1]
        others = ", ".join(f"{path} ({count})" for count, path in found[1:4])
        print(f"tokens: using {source} ({found[0][0]} colours)" + (f"; also saw {others}" if others else ""),
              file=sys.stderr)

    light, dark = read_palette(source, args.light, args.dark)
    if not light:
        print(f"tokens: no light palette in {source}. Name it with --light.", file=sys.stderr)
        return 1
    css = render(source, light, dark)
    if args.output == "-":
        sys.stdout.write(css)
    else:
        os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
        with open(args.output, "w", encoding="utf-8") as handle:
            handle.write(css)
    print(f"tokens: {len(light)} light, {len(dark)} dark from {source}"
          + ("" if args.output == "-" else f" -> {args.output}"), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
