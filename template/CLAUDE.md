# CLAUDE.md

## Project

{{PROJECT_NAME}}. *(One line on what this is and what stack it runs on. Replace this parenthesis.)*

## House style

This repo follows the `hexagram` plugin. **The rules are not copied here**, which is the point: they
live in one place and every repo picks up the same version.

The harness lists each skill with when it applies.

Canonical architecture spec: <https://imgabriel.dev/architecture/>.

### Two rules that always apply

A skill loads when the task matches it. These two match everything, so they are stated here instead:

- **Everything that lands in this repo is in English.** Code, comments, docstrings, test names, docs,
  commit messages, branch names, resource names. The `language` skill has the exceptions and the
  quote-versus-literal test.
- **No commit carries AI attribution.** No `Co-Authored-By: … Claude`, no "Generated with". The
  `.githooks/commit-msg` hook strips it from every commit written here; this line is why. A human
  co-author is untouched.

**What is true of THIS project** goes in `docs/architecture/ARCHITECTURE.md`: the shape as built, dated
decisions, where it diverges from the house style and why, and its own known gaps.

## Structure

```
.claude/
  settings.json   # hooks and statusline
  statusline.sh
.githooks/
  commit-msg      # strips AI attribution. Wired by `git config core.hooksPath .githooks`
.mcp.json         # obsidian MCP → ./docs
docs/             # Obsidian vault, see docs/README.md
```

## Commands

*(build · test · lint · deploy — fill these in as they exist. An empty section is fine; a stale one is not.)*
