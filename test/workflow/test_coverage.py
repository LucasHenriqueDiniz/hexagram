import importlib.util
import io
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout

_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "skills", "workflow", "coverage.py")
_spec = importlib.util.spec_from_file_location("coverage_check", _PATH)
Coverage = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(Coverage)

PITCH = "---\nstatus: active\n---\n\n# Pitch\n\n## Success Criteria\n{}\n## Notes\n\n- [ ] not a criterion\n"


class CriteriaTest(unittest.TestCase):
    def test_a_pitch_without_ids_opts_out(self):
        self.assertEqual(([], []), Coverage.criteria(PITCH.format("- [ ] works\n- [ ] fast\n")))

    def test_ids_are_read_in_order_and_other_sections_ignored(self):
        ids, bad = Coverage.criteria(PITCH.format("- [ ] SC-1: works\n- [x] SC-2 fast\n"))

        self.assertEqual(["SC-1", "SC-2"], ids)
        self.assertEqual([], bad)

    def test_a_line_without_an_id_beside_ids_is_malformed(self):
        ids, bad = Coverage.criteria(PITCH.format("- [ ] SC-1: works\n- [ ] fast\n"))

        self.assertEqual(["SC-1"], ids)
        self.assertEqual(["fast (no id)"], bad)

    def test_a_duplicate_id_is_malformed(self):
        _, bad = Coverage.criteria(PITCH.format("- [ ] SC-1: a\n- [ ] SC-1: b\n"))

        self.assertEqual(["SC-1: b (duplicate id)"], bad)

    def test_an_id_typed_wrong_everywhere_still_opts_in(self):
        # Otherwise one consistent typo switches the check off in silence.
        ids, bad = Coverage.criteria(PITCH.format("- [ ] SC1: a\n- [ ] sc-2: b\n"))

        self.assertEqual([], ids)
        self.assertEqual(2, len(bad))


class ClaimsTest(unittest.TestCase):
    def test_inline(self):
        self.assertEqual((["SC-1", "SC-3"], []),
                         Coverage.claims("---\nsatisfies: SC-1, SC-3\n---\n# S\n"))

    def test_bracketed(self):
        self.assertEqual((["SC-1", "SC-3"], []),
                         Coverage.claims("---\nsatisfies: [SC-1, SC-3]\n---\n# S\n"))

    def test_block_list(self):
        self.assertEqual((["SC-1", "SC-3"], []),
                         Coverage.claims("---\nsatisfies:\n  - SC-1\n  - SC-3\nstatus: todo\n---\n"))

    def test_a_token_that_is_not_an_id_is_malformed(self):
        self.assertEqual((["SC-1"], ["SC3"]),
                         Coverage.claims("---\nsatisfies: SC-1, SC3\n---\n"))

    def test_no_frontmatter_claims_nothing(self):
        self.assertEqual(([], []), Coverage.claims("# Slice\n\nsatisfies: SC-1\n"))


class CheckTest(unittest.TestCase):
    def setUp(self):
        self.docs = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.docs, ignore_errors=True)

    def write(self, rel, text):
        path = os.path.join(self.docs, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def run_main(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = Coverage.main([self.docs])
        return code, buf.getvalue()

    def test_no_pitch_with_ids_prints_nothing_and_passes(self):
        self.write("pitches/a.md", PITCH.format("- [ ] works\n"))
        self.write("pitches/README.md", PITCH.format("- [ ] SC-1: index, not a pitch\n"))
        self.write("plans/a/slice-01-x.md", "# Slice\n")

        self.assertEqual((0, ""), self.run_main())

    def test_full_coverage_passes_with_a_summary(self):
        self.write("pitches/a.md", PITCH.format("- [ ] SC-1: x\n- [ ] SC-2: y\n"))
        self.write("plans/a/slice-01-x.md", "---\nsatisfies: SC-1\n---\n")
        self.write("plans/a/slice-02-y.md", "---\nsatisfies: SC-2\n---\n")
        self.write("plans/a/slice-03-setup.md", "# Setup\n")

        code, out = self.run_main()

        self.assertEqual(0, code)
        self.assertIn("2 of 2 criteria covered by 3 slice(s); 1 slice(s) claim nothing", out)

    def test_uncovered_and_unknown_both_fail(self):
        self.write("pitches/a.md", PITCH.format("- [ ] SC-1: x\n- [ ] SC-2: y\n"))
        self.write("plans/a/slice-01-x.md", "---\nsatisfies: SC-1, SC-9\n---\n")

        code, out = self.run_main()

        self.assertEqual(1, code)
        self.assertIn("uncovered: SC-2", out)
        self.assertIn("unknown: plans/a/slice-01-x.md claims SC-9", out)

    def test_a_malformed_claim_fails(self):
        self.write("pitches/a.md", PITCH.format("- [ ] SC-1: x\n"))
        self.write("plans/a/slice-01-x.md", "---\nsatisfies: SC-1, sc1\n---\n")

        code, out = self.run_main()

        self.assertEqual(1, code)
        self.assertIn("malformed claim: sc1", out)

    def test_client_work_is_checked_against_its_own_plans(self):
        self.write("clients/acme/pitches/a.md", PITCH.format("- [ ] SC-1: x\n"))
        self.write("plans/a/slice-01-x.md", "---\nsatisfies: SC-1\n---\n")

        code, out = self.run_main()

        self.assertEqual(1, code, "a house plan must not cover a client pitch of the same name")
        self.assertIn("clients/acme/pitches/a.md", out)


if __name__ == "__main__":
    unittest.main()
