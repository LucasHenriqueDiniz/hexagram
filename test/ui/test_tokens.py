import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest

_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "skills", "ui", "tokens.py")
_spec = importlib.util.spec_from_file_location("ui_tokens", _PATH)
Tokens = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(Tokens)


class CssTest(unittest.TestCase):
    def test_root_is_light_and_dark_class_is_dark(self):
        light, dark = Tokens.parse_css(":root { --bg: #fff; --ink: #111 } .dark { --bg: #000 }")

        self.assertEqual(dict(light), {"--bg": "#fff", "--ink": "#111"})
        self.assertEqual(dict(dark), {"--bg": "#000"})

    def test_a_dark_media_query_nested_under_root_is_dark(self):
        css = ':root:not(.light):not([data-theme="light"]) { @media (prefers-color-scheme: dark) { --bg: #000; } }'

        light, dark = Tokens.parse_css(css)

        self.assertEqual(dict(light), {})
        self.assertEqual(dict(dark), {"--bg": "#000"})

    def test_tailwind_theme_and_layered_root_are_light(self):
        css = "@theme inline { --color-bg: var(--bg); } @layer base { :root { --bg: oklch(0.97 0.01 95); } }"

        light, _ = Tokens.parse_css(css)

        self.assertEqual(dict(light), {"--color-bg": "var(--bg)", "--bg": "oklch(0.97 0.01 95)"})

    def test_a_component_scoped_property_is_not_a_token(self):
        light, dark = Tokens.parse_css(".btn { --pad: 8px } :root { --bg: #fff }")

        self.assertEqual(list(light), ["--bg"])
        self.assertEqual(dict(dark), {})

    def test_a_data_uri_cut_by_its_semicolon_is_dropped(self):
        css = ':root { --pattern: url("data:image/svg+xml;utf8,<svg/>"); --bg: #fff; }'

        light, _ = Tokens.parse_css(css)

        self.assertEqual(dict(light), {"--bg": "#fff"})

    def test_comments_are_ignored_and_the_last_declaration_wins(self):
        light, _ = Tokens.parse_css(":root { /* --bg: red; */ --bg: #fff; } :root { --bg: #eee; }")

        self.assertEqual(dict(light), {"--bg": "#eee"})


QI_STYLE = """
// Theme. See https://example.com/docs for the roles.
export interface Palette { background: string; }
const light: Palette = {
  background: "#FFFFFF",
  textMuted: "#63637E",  // muted
  gradientBrand: ["#6A5CF5", "#4A3FD6"],
  category: { patterns: "#5B4FE9" },
  shadow: "#14142B" as const,
  computed: "#000" + suffix,
};
const dark: Palette = {
  background: "#0D0D18",
  textMuted: "#A2A2C0",
};
export const palettes: Record<ColorMode, Palette> = { light, dark };
export const spacing = { xs: 4, md: 12 } as const;
export const radius = { sm: 8 } as const;
"""


class ModuleTest(unittest.TestCase):
    def test_light_and_dark_objects_become_kebab_tokens(self):
        light, dark = Tokens.parse_module(QI_STYLE)

        self.assertEqual(light["--background"], "#FFFFFF")
        self.assertEqual(light["--text-muted"], "#63637E")
        self.assertEqual(dark["--text-muted"], "#A2A2C0")

    def test_nested_objects_prefix_and_arrays_number(self):
        light, _ = Tokens.parse_module(QI_STYLE)

        self.assertEqual(light["--category-patterns"], "#5B4FE9")
        self.assertEqual(light["--gradient-brand-1"], "#6A5CF5")
        self.assertEqual(light["--gradient-brand-2"], "#4A3FD6")

    def test_as_const_keeps_the_literal_and_an_expression_is_skipped(self):
        light, _ = Tokens.parse_module(QI_STYLE)

        self.assertEqual(light["--shadow"], "#14142B")
        self.assertNotIn("--computed", light)

    def test_a_declaration_after_as_const_is_still_read(self):
        # `} as const;` once read as `const ;`, which swallowed the next declaration whole.
        light, _ = Tokens.parse_module(QI_STYLE)

        self.assertEqual(light["--spacing-md"], "12px")
        self.assertEqual(light["--radius-sm"], "8px")

    def test_a_spread_is_followed(self):
        source = """
export const lightColors = { bg: '#F6F8FB', brand: '#E11D2A' } as const;
export const darkColors: ThemeColors = { ...lightColors, bg: '#0F1115' };
"""
        _, dark = Tokens.parse_module(source)

        self.assertEqual(dict(dark), {"--bg": "#0F1115", "--brand": "#E11D2A"})

    def test_light_and_dark_nested_under_one_object(self):
        source = "export const Colors = { light: { text: '#11181C' }, dark: { text: '#ECEDEE' } };"

        light, dark = Tokens.parse_module(source)

        self.assertEqual(dict(light), {"--text": "#11181C"})
        self.assertEqual(dict(dark), {"--text": "#ECEDEE"})

    def test_names_that_do_not_say_light_are_given_explicitly(self):
        source = "const day = { bg: '#fff' }; const night = { bg: '#000' };"

        light, dark = Tokens.parse_module(source, light_name="day", dark_name="night")

        self.assertEqual(dict(light), {"--bg": "#fff"})
        self.assertEqual(dict(dark), {"--bg": "#000"})


class OutputTest(unittest.TestCase):
    def test_render_carries_the_source_and_both_dark_switches(self):
        light, dark = Tokens.parse_css(":root { --bg: #fff } .dark { --bg: #000 }")

        css = Tokens.render("src/app.css", light, dark)

        self.assertIn('--ui-tokens-source: "src/app.css";', css)
        self.assertIn("@media (prefers-color-scheme: dark)", css)
        self.assertIn(':root[data-theme="dark"]', css)

    def test_a_palette_with_no_dark_has_no_dark_blocks(self):
        css = Tokens.render("a.css", {"--bg": "#fff"}, {})

        self.assertNotIn("prefers-color-scheme", css)

    def test_the_walk_takes_the_richest_file_and_skips_node_modules(self):
        with tempfile.TemporaryDirectory() as root:
            for rel, text in (("src/theme.ts", "const light = { a: '#111', b: '#222' };"),
                              ("src/styles.css", ":root { --a: #111 }"),
                              ("node_modules/x/colors.ts", "const light = {a:'#111',b:'#222',c:'#333',d:'#444'};")):
                os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
                with open(os.path.join(root, rel), "w") as handle:
                    handle.write(text)

            found = Tokens.candidates(root)

        self.assertEqual(found, [(2, os.path.join("src", "theme.ts")), (1, os.path.join("src", "styles.css"))])

    def test_cli_writes_the_file_and_refuses_a_source_with_no_palette(self):
        with tempfile.TemporaryDirectory() as root:
            good, bad, out = (os.path.join(root, n) for n in ("app.css", "empty.css", "ui/ui-tokens.css"))
            with open(good, "w") as handle:
                handle.write(":root { --bg: #fff }")
            with open(bad, "w") as handle:
                handle.write("body { color: red }")

            ok = subprocess.run([sys.executable, _PATH, good, "-o", out], capture_output=True, text=True)
            refused = subprocess.run([sys.executable, _PATH, bad], capture_output=True, text=True)
            with open(out) as handle:
                written = handle.read()

        self.assertEqual(ok.returncode, 0, ok.stderr)
        self.assertIn("--bg: #fff;", written)
        self.assertEqual(refused.returncode, 1)
        self.assertIn("no light palette", refused.stderr)


if __name__ == "__main__":
    unittest.main()
