#!/usr/bin/env bash
# worktree-docs.sh — SessionStart hook. Tells a session in a linked git worktree where the workflow
# docs it cannot see actually are.
#
# The problem it solves: a worktree holds only what git tracks. Repos that ignore docs/ on purpose
# (work repos keep pitches and plans out of the shared tree), or that have not committed a pitch
# yet, start every worktree session blind: no pitch, no slice, no research. Measured on this
# author's machine before this hook existed: the three work repos never shipped docs/ to any of
# their worktrees, and side sessions had to copy docs over by hand.
#
# How it behaves:
#
#   * Silent unless it has something to say. SessionStart stdout is injected into the context of
#     every session; a main checkout, a repo with no docs/, or a worktree that already has every
#     doc gets no line at all.
#   * It names only docs the worktree LACKS and git does not track in the main checkout. A tracked
#     doc that differs by branch is ordinary git, and merging is the answer, not this hook.
#   * Read-only, and it never fails the session. Every path exits 0.
#
# Opt out with HEXAGRAM_NO_WORKTREE_DOCS=1.

[ "${HEXAGRAM_NO_WORKTREE_DOCS:-0}" = "1" ] && exit 0
command -v git >/dev/null 2>&1 || exit 0

DIR="${CLAUDE_PROJECT_DIR:-$PWD}"
cd "$DIR" 2>/dev/null || exit 0

abs() { ( cd "$1" 2>/dev/null && pwd -P ); }

git_dir=$(git rev-parse --git-dir 2>/dev/null) || exit 0
common=$(git rev-parse --git-common-dir 2>/dev/null) || exit 0
# Relative to the cwd in a main checkout, absolute in a worktree, so compare resolved paths.
[ "$(abs "$git_dir")" = "$(abs "$common")" ] && exit 0

top=$(git rev-parse --show-toplevel 2>/dev/null) || exit 0
# The first entry of `worktree list` is always the main checkout.
main=$(git worktree list --porcelain 2>/dev/null | sed -n 's/^worktree //p' | head -1)
if [ -z "$main" ] || [ ! -d "$main/docs" ]; then
  exit 0
fi

# Every doc file under the main checkout's docs/ that git does not track there. No
# --exclude-standard on purpose: an ignored docs/ is the main case this exists for.
missing=()
while IFS= read -r rel; do
  [ -e "$top/$rel" ] || missing+=("$rel")
done < <(git -C "$main" ls-files --others -- docs 2>/dev/null | grep -E '\.(md|canvas|excalidraw)$' | grep -v '/\.obsidian/')

n=${#missing[@]}
[ "$n" -eq 0 ] && exit 0

printf 'hexagram: this session runs in a linked git worktree (%s).\n' "$top"
printf '%s workflow doc(s) are not tracked by git, so they exist only in the main checkout: %s/docs\n' "$n" "$main"
printf 'Read pitches, plans and research there by absolute path, and update them there: this worktree has no copy.\n'
# One line per folder rather than a sample of files: "plans: 58" says where to look, five
# alphabetical paths do not.
printf '%s\n' "${missing[@]}" | awk -F/ '{ print (NF > 2 ? $2 : ".") }' | sort | uniq -c |
  while read -r count folder; do
    if [ "$folder" = "." ]; then
      printf '  %s/docs/ (top level)  %s\n' "$main" "$count"
    else
      printf '  %s/docs/%s/  %s\n' "$main" "$folder" "$count"
    fi
  done
exit 0
