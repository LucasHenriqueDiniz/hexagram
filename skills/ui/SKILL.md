---
name: ui
description: Use when a slice changes what a screen looks like - a new screen, panel, modal or layout, on the web or in a React Native/Expo app. Puts two to four mockups in the app's own palette in front of the human before any code, gates them for accessibility in light and dark, and gates the built screen the same way.
---

# UI: mockups before screens, and one gate for both

Iterating on a mockup costs minutes; iterating on a built screen costs a day. So a slice that changes
what a screen looks like gets its options in front of the human before its code, between the plan and
the implementation in the `workflow` skill. Skip the step for copy changes and for a fix that puts a
screen back to its existing design. A project turns it off with a line in its `CLAUDE.md`,
`UI options: off`; then decide the layout yourself and say so in the slice.

## Web or app: the rules that differ

`gate.py` reads the profile from the mockup's `<html data-profile>`, or for a built screen from the
nearest `package.json`: `react-native` or `expo` means app.

| | web | app (React Native, Expo) |
|---|---|---|
| frame | the app's content width, 1280 px unless it is narrower | a phone, 390 × 844, with the status bar and home indicator reserved |
| smallest target | 24 × 24 CSS px, with WCAG's spacing exception | 48 × 48, no exception: Android recommends 48 dp, Apple's default control is 44 pt |
| type | the app's font stack | the system font, `system-ui` |
| navigation | the app's own | top-level sections in a bottom tab bar, back in the header |
| hover | may add, never the only way in | none: everything is reachable by tap |
| safe areas | none | no control in the reserved bands; the gate checks |
| built screen | the dev server's URL | Expo web, served locally (see the last section) |

Sources: [WCAG 2.2 SC 2.5.8](https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum.html) (24 ×
24, and its exceptions); Apple HIG, Accessibility (28 × 28 pt minimum, 44 × 44 pt default); Android,
[Make apps more accessible](https://developer.android.com/guide/topics/ui/accessibility/apps) (48 dp).
A site checked on a phone keeps the web rules at phone width: `--profile web --viewport phone`.

## 1. Tokens from the app's palette

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/skills/ui/tokens.py" -o docs/ui/slice-03-onboarding/ui-tokens.css
```

It finds the palette itself: the stylesheet's custom properties (`:root` light; `.dark`,
`[data-theme="dark"]` or a dark media query, dark), or the theme module's objects whose names say light
and dark (`textMuted: "#63637E"` becomes `--text-muted`). It prints which file it took and what else it
saw; pass the file when it took the wrong one, and `--light`/`--dark` when the objects are named
otherwise. A mockup in colours the app does not have decides nothing.

## 2. Two to four options, from the template

Copy `template.html` (beside this file) to `docs/ui/slice-03-onboarding/round-1.html`, set
`data-profile`, map the alias block to the token names, and replace the two example options. The page
builds its tabs from the `[data-option]` sections and has a light/dark switch.

- **Genuinely different options**: layout, navigation, density. Four colour variants of one idea is one
  option, and it wastes the round.
- **The real viewport.** A layout that fits only because the mockup was wider than the app is a false
  pass.
- **The app's components where they exist**, so the chosen option maps to code that is already there.
- **No "recommended" badge.** Give your recommendation in chat, where it reads as an opinion.
- **A `data-testid` on every control**, prefixed by option: `a-email`, `b-submit`. React Native's `testID`
  is `data-testid` on web, so they become the e2e hooks.
- **Four to eight aspects per option**, as things a non-designer reacts to: `bottom tab bar`, `inline
  editing`. The next round is built from the ones the human picks.
- **Colours only by token.** A hex in an option is a colour the app does not have.

## 3. Gate it

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/skills/ui/gate.py" docs/ui/slice-03-onboarding/round-1.html
```

Headless Chrome loads the page in light and dark and audits each option on its own. It fails on axe's
WCAG 2.2 AA rules (contrast 4.5:1, names, labels, alt text), a target under the profile's minimum,
content wider than the frame, and, on a mockup only: a control without `data-testid`, a control in a
safe-area band, `ui-tokens.css` not loading, and a `var()` that is not a token.

Exit 0 clean, 1 findings, 2 it could not run. **A failing page is fixed, never excused by weakening the
audit**: these are the screens we would ship. When the app's own pairing fails, such as white on a
mid-tone brand colour in dark, fix it in the mockup and report it as a product issue. **Exit 2 is not a
pass.** No Chrome, a page that did not load, or a screen that rendered nothing is said as such in the
slice; "not gated" is a fact worth recording, a quiet skip is not.

## 4. Ask

Open the page for the human (`open` on macOS) and ask in chat which option it is, or which aspects to
carry into another round. When they want another round, build round 2 from their favourite plus the
aspects they picked, add one or two alternatives for what the picks left open, and gate it again.

## 5. Write it back to the slice

The implementer builds from the slice and never reopens the mockup to guess:

```markdown
## UI

Chosen: option B of docs/ui/slice-03-onboarding/round-2.html
Kept: bottom tab bar, inline editing
testids: b-email, b-submit, b-tab-results
Gate: 2026-12-10, light and dark clean, profile app
```

## 6. Gate the built screen

The same gate, on the URL, with a selector only that screen has:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/skills/ui/gate.py" http://localhost:5173/settings --wait-for '[data-testid="b-submit"]'
```

It prints what it audited. **Always pass `--wait-for`**: without it, a route that fell through to the
404 screen or a login wall is audited and called clean. That is how this gate's first run on a real
app passed seven screens that were all "page not found". A slice's `Done when` can be this command's
exit 0.

For an Expo app, export it for web and serve the export. `expo serve` serves `dist/`, where the export
writes, and answers `/settings` the way a host does. A plain static server only has `/settings.html`,
and the router reads that path as a route that does not exist.

```bash
npx expo export --platform web && npx expo serve --port 8081
```

Two things the web build of a native app gets wrong, both met on a real app:

- **A native-only module stops the export.** An ads or payments SDK with no web build fails the bundle.
  Give it a `.web.ts` stand-in in the app, or the screens cannot be gated at all.
- **Widgets the platform draws are measured as their web stand-ins.** `Switch`, `Slider` and `Picker`
  render differently on web, so a size finding on one is checked on the device before it is fixed.
  Everything the app lays out itself is measured as it is.
