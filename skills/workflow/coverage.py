#!/usr/bin/env python3
"""Checks that a plan covers its pitch: every success criterion is claimed by a
slice, and no slice claims a criterion the pitch does not have.

    python3 coverage.py docs

A pitch opts in by giving its criteria ids, ``- [ ] SC-1: ...``. A slice claims
them in its frontmatter, ``satisfies: SC-1, SC-3``. A pitch with no ids is
skipped without a word, so a plan of three slices pays nothing for a check it
does not need; the run prints nothing at all when no pitch uses ids.

What it reports, per pitch that uses ids:

    uncovered   a criterion no slice claims
    unknown     a slice claims an id the pitch does not have
    malformed   a criterion line with no id beside ones that have one, a
                duplicate id, or a claim that is not SC-<n>. A line the parser
                cannot read is a finding, never a silent miss

Exit 0 when nothing is wrong, 1 when anything above was found, 2 on usage.

The join between a pitch and its slices is the one the board already uses: the
pitch's file name is the plan's directory name. Client work under
``clients/<client>/`` is checked the same way.

PORTABILITY. Stdlib only, Python 3.9, for the same reasons as the board sync:
the plugin is cloned with no install step and macOS ships 3.9.
"""

import glob
import os
import re
import sys

SECTION = re.compile(r"^##\s+Success criteria\s*$(.*?)(?=^##\s|\Z)", re.I | re.M | re.S)
ITEM = re.compile(r"^\s*[-*]\s+(?:\[[ xX]\]\s+)?(.*\S)\s*$")
CRITERION_ID = re.compile(r"^(SC-\d+)(?=[\s:.)-]|$)")
LOOKS_LIKE_ID = re.compile(r"^\W*s\W*c\W*-?\s*\d+", re.I)
CLAIM = re.compile(r"^SC-\d+$")
FENCE = re.compile(r"\A---\r?\n(.*?)\r?\n---", re.S)


def criteria(text):
    """-> (ids in order, malformed lines). ([], []) when the pitch uses no ids,
    which is how a pitch stays out of the check."""
    hit = SECTION.search(text)
    if not hit:
        return [], []
    items = [m.group(1) for m in map(ITEM.match, hit.group(1).splitlines()) if m]
    found = [(item, CRITERION_ID.match(item)) for item in items]
    # An id typed wrong everywhere ("SC1", "sc-1") still opts the pitch in:
    # otherwise one consistent typo would switch the whole check off in silence.
    if not any(m or LOOKS_LIKE_ID.match(item) for item, m in found):
        return [], []

    ids, malformed, seen = [], [], set()
    for item, m in found:
        if not m:
            reason = "not SC-<n>" if LOOKS_LIKE_ID.match(item) else "no id"
            malformed.append("{} ({})".format(item, reason))
            continue
        if m.group(1) in seen:
            malformed.append("{} (duplicate id)".format(item))
            continue
        seen.add(m.group(1))
        ids.append(m.group(1))
    return ids, malformed


def claims(text):
    """-> (ids, malformed tokens) from `satisfies:` in the frontmatter.

    Three spellings, because all three are what a person writes by hand:
    ``SC-1, SC-2``, ``[SC-1, SC-2]``, and a block list of ``- SC-1`` lines.
    """
    fm = FENCE.match(text)
    if not fm:
        return [], []
    lines = fm.group(1).splitlines()
    raw = []
    for i, line in enumerate(lines):
        if not line.startswith("satisfies:"):
            continue
        inline = line[len("satisfies:"):].strip()
        if inline:
            raw = [t for t in re.split(r"[,\s]+", inline.strip("[]")) if t]
        else:
            for nxt in lines[i + 1:]:
                item = re.match(r"^\s+-\s*(.*\S)\s*$", nxt)
                if not item:
                    break
                raw.append(item.group(1))
        break
    raw = [t.strip("\"'") for t in raw]
    return [t for t in raw if CLAIM.match(t)], [t for t in raw if not CLAIM.match(t)]


def pitch_roots(docs_root):
    """Every folder that holds pitches/ and plans/ side by side."""
    roots = [docs_root]
    roots += sorted(glob.glob(os.path.join(docs_root, "clients", "*")))
    return [r for r in roots if os.path.isdir(os.path.join(r, "pitches"))]


def check(docs_root):
    """-> list of (pitch path, summary, [finding]) for every pitch that uses ids."""
    results = []
    for root in pitch_roots(docs_root):
        for pitch in sorted(glob.glob(os.path.join(root, "pitches", "*.md"))):
            if os.path.basename(pitch) == "README.md":
                continue
            with open(pitch, encoding="utf-8") as fh:
                ids, malformed = criteria(fh.read())
            if not ids and not malformed:
                continue

            feature = os.path.basename(pitch)[:-3]
            slices = sorted(glob.glob(os.path.join(root, "plans", feature, "slice-*.md")))
            findings = ["malformed criterion: " + m for m in malformed]
            claimed = {}
            silent = 0
            for path in slices:
                with open(path, encoding="utf-8") as fh:
                    good, bad = claims(fh.read())
                if not good and not bad:
                    silent += 1
                rel = os.path.relpath(path, docs_root)
                findings += ["malformed claim: {} in {}".format(t, rel) for t in bad]
                for sc in good:
                    claimed.setdefault(sc, []).append(rel)
                    if sc not in ids:
                        findings.append("unknown: {} claims {}, which the pitch does not have"
                                        .format(rel, sc))
            uncovered = [sc for sc in ids if sc not in claimed]
            findings += ["uncovered: {} is claimed by no slice".format(sc) for sc in uncovered]

            summary = "{} of {} criteria covered by {} slice(s)".format(
                len(ids) - len(uncovered), len(ids), len(slices))
            if silent:
                summary += "; {} slice(s) claim nothing".format(silent)
            results.append((os.path.relpath(pitch, docs_root), summary, findings))
    return results


def main(argv):
    if len(argv) != 1:
        sys.stderr.write("usage: coverage.py <docs-root>\n")
        return 2
    if not os.path.isdir(argv[0]):
        sys.stderr.write("not a directory: {}\n".format(argv[0]))
        return 2

    failed = False
    for pitch, summary, findings in check(argv[0]):
        print("{}: {}".format(pitch, summary))
        for f in findings:
            print("  " + f)
        failed = failed or bool(findings)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
