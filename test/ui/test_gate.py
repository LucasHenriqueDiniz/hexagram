import importlib.util
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

_UI = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "skills", "ui")
_PATH = os.path.join(_UI, "gate.py")
_spec = importlib.util.spec_from_file_location("ui_gate", _PATH)
Gate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(Gate)

try:
    CHROME = Gate.find_chrome(None)
except Gate.GateError:
    CHROME = None

# The names the template's alias block maps from, as a shadcn-style web app spells them.
TOKENS = """:root {
  --ui-tokens-source: "test";
  --background: #ffffff; --card: #f4f4f5; --foreground: #18181b; --muted-foreground: #52525b;
  --border: #e4e4e7; --primary: #1d4ed8; --primary-foreground: #ffffff;
}
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) {
  --background: #09090b; --card: #18181b; --foreground: #fafafa; --muted-foreground: #a1a1aa;
  --border: #27272a; --primary: #2563eb; --primary-foreground: #ffffff;
} }
"""

# One defect per option, each copied from option A. The gate has to name exactly that rule.
DEFECTS = {
    "C": ("color-contrast", 'class="bar"><h2>Practice</h2><p>',
          'class="bar"><h2>Practice</h2><p style="color: var(--app-line)">'),
    "D": ("target-size", '<button class="cta" data-testid="d-start">',
          '<button class="cta" data-testid="d-start" style="min-height: 0; height: 30px">'),
    "E": ("testid", '<button data-testid="e-topic-matrices">', "<button>"),
    "F": ("safe-area", '<div class="status-bar" data-safe-area></div>',
          '<div class="status-bar" data-safe-area><button data-testid="f-back" '
          'style="width: 48px; height: 48px">Back</button></div>'),
    "G": ("overflow", '<div class="bar">', '<div class="bar" style="width: 520px">'),
    "H": ("button-name",
          '<button data-testid="h-topic-vocabulary">Vocabulary <span aria-hidden="true">›</span></button>',
          '<button data-testid="h-topic-vocabulary"><span aria-hidden="true">›</span></button>'),
}


def _template() -> str:
    return pathlib.Path(_UI, "template.html").read_text(encoding="utf-8")


def _option_a(page: str) -> str:
    return re.search(r'<section data-option="A".*?</section>', page, re.S).group(0)


def _page_with_defects() -> str:
    page = _template()
    section_a = _option_a(page)
    extra = []
    for letter, (_, old, new) in DEFECTS.items():
        section = section_a.replace('data-option="A"', f'data-option="{letter}" hidden')
        section = section.replace('data-testid="a-', f'data-testid="{letter.lower()}-')
        assert old in section, letter
        extra.append(section.replace(old, new, 1))
    # A horizontal scroller is allowed its content; it must not read as overflow.
    carousel = section_a.replace('data-option="A"', 'data-option="I" hidden').replace(
        'data-testid="a-', 'data-testid="i-').replace(
        '<ul class="rows">', '<div style="display: flex; overflow-x: auto; overflow-y: hidden">'
        '<span style="flex: none; width: 600px">a wide row</span></div><ul class="rows">')
    return page.replace("<script>", "\n".join(extra + [carousel]) + "\n<script>", 1)


def _run(*args, env=None):
    result = subprocess.run([sys.executable, _PATH, *args, "--json", "--settle", "0"],
                            capture_output=True, text=True, env=env, timeout=180)
    data = json.loads(result.stdout) if result.stdout.strip().startswith("{") else None
    return result.returncode, data, result.stderr


class ProfileTest(unittest.TestCase):
    def test_the_profile_comes_from_the_html_tag_not_the_css_that_names_both(self):
        with tempfile.TemporaryDirectory() as root:
            path = pathlib.Path(root, "round-1.html")
            path.write_text('<html lang="en" data-profile="app"><style>html[data-profile="web"] x {}</style>')

            profile = Gate.page_profile(path)

        self.assertEqual(profile, "app")

    def test_react_native_in_the_nearest_package_json_means_app(self):
        with tempfile.TemporaryDirectory() as root:
            app, web = pathlib.Path(root, "app", "src"), pathlib.Path(root, "web")
            app.mkdir(parents=True)
            web.mkdir()
            pathlib.Path(root, "app", "package.json").write_text('{"dependencies": {"react-native": "0.81.5"}}')
            pathlib.Path(root, "web", "package.json").write_text('{"devDependencies": {"vite": "8"}}')

            self.assertEqual(Gate.repo_profile(app), "app")
            self.assertEqual(Gate.repo_profile(web), "web")

    def test_findings_in_both_themes_print_once(self):
        finding = {"scope": "screen", "rule": "testid", "where": "button", "detail": "x"}
        contrast = {"scope": "screen", "rule": "color-contrast", "where": "p", "detail": "3:1"}

        grouped = Gate.group({"light": {"findings": [finding, contrast]}, "dark": {"findings": [finding]}})

        self.assertEqual([(themes, f["rule"]) for themes, f in grouped],
                         [("light+dark", "testid"), ("light", "color-contrast")])


class DidNotRunTest(unittest.TestCase):
    def test_no_chrome_is_exit_2_never_a_pass(self):
        with tempfile.TemporaryDirectory() as root:
            page = pathlib.Path(root, "round-1.html")
            page.write_text(_template())

            code, _, stderr = _run(str(page), env=dict(os.environ, CHROME_BIN="/nonexistent/chrome"))

        self.assertEqual(code, 2)
        self.assertIn("cannot run", stderr)

    def test_a_missing_file_is_exit_2(self):
        code, _, _ = _run("/nonexistent/round-1.html")

        self.assertEqual(code, 2)


@unittest.skipUnless(CHROME, "no Chrome on this machine")
class ChromeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.TemporaryDirectory()
        root = pathlib.Path(cls.root.name)
        (root / "ui-tokens.css").write_text(TOKENS)
        (root / "clean.html").write_text(_template())
        (root / "defects.html").write_text(_page_with_defects())
        (root / "bare").mkdir()
        (root / "bare" / "round-1.html").write_text(_template())
        (root / "dark").mkdir()
        (root / "dark" / "ui-tokens.css").write_text(TOKENS.replace("--primary: #2563eb", "--primary: #3b82f6"))
        (root / "dark" / "round-1.html").write_text(_template())
        (root / "empty.html").write_text('<!doctype html><html lang="en"><title>e</title><body></body></html>')
        (root / "screen.html").write_text(
            '<!doctype html><html lang="en"><meta name="viewport" content="width=device-width">'
            '<title>s</title><body style="margin:0">'
            '<main><button style="width:30px;height:30px">Go</button>'
            '<div style="width:600px">wide</div></main></body></html>')

    @classmethod
    def tearDownClass(cls):
        cls.root.cleanup()

    def path(self, name):
        return str(pathlib.Path(self.root.name, name))

    def test_the_template_passes_in_both_themes(self):
        code, data, stderr = _run(self.path("clean.html"))

        self.assertEqual(code, 0, stderr)
        self.assertEqual(data["findings"], [])
        self.assertEqual(data["profile"], "app")

    def test_each_planted_defect_is_named_by_its_own_rule_and_nothing_else(self):
        code, data, stderr = _run(self.path("defects.html"))
        by_option = {}
        for f in data["findings"]:
            by_option.setdefault(f["scope"], set()).add(f["rule"])

        self.assertEqual(code, 1, stderr)
        expected = {f"option {letter}": {rule} for letter, (rule, *_) in DEFECTS.items()}
        self.assertEqual(by_option, expected)

    def test_a_page_whose_tokens_did_not_load_fails(self):
        code, data, _ = _run(self.path("bare/round-1.html"))

        self.assertEqual(code, 1)
        self.assertIn("tokens", {f["rule"] for f in data["findings"]})
        self.assertIn("unknown-token", {f["rule"] for f in data["findings"]})

    def test_a_pairing_that_fails_only_in_dark_is_reported_for_dark_only(self):
        # White on #3b82f6 is 3.67:1. Light mode's #1d4ed8 passes, so only an emulated dark run sees it.
        code, data, _ = _run(self.path("dark/round-1.html"))

        self.assertEqual(code, 1)
        self.assertEqual({(f["themes"], f["rule"]) for f in data["findings"]}, {("dark", "color-contrast")})

    def test_a_screen_that_rendered_nothing_is_exit_2_not_clean(self):
        code, _, stderr = _run(pathlib.Path(self.path("empty.html")).as_uri(), "--profile", "web")

        self.assertEqual(code, 2)
        self.assertIn("nothing to vouch for", stderr)

    def test_a_built_screen_is_judged_at_the_phone_viewport(self):
        url = pathlib.Path(self.path("screen.html")).as_uri()

        code, data, _ = _run(url, "--profile", "app", "--theme", "light")

        self.assertEqual(code, 1)
        self.assertEqual({f["rule"] for f in data["findings"]}, {"target-size", "overflow"})
        self.assertEqual({f["scope"] for f in data["findings"]}, {"screen"})


if __name__ == "__main__":
    unittest.main()
