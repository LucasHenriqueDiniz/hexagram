import unittest

from board_test_helper import Board


def slice_(path, status, **data):
    if status:
        data["status"] = status
    return Board.Doc(path=path, kind="slice", title=path, status=status or "todo",
                     uuid=None, body="", data=data)


class UnverifiedTest(unittest.TestCase):
    """`verified:` is opt-in by use: silent until one slice carries it, then
    every done slice without a dated record is reported."""

    def test_a_repo_that_never_used_the_key_reports_nothing(self):
        docs = [slice_("a.md", "done"), slice_("b.md", "done")]

        self.assertEqual([], Board.unverified(docs))

    def test_once_one_slice_uses_it_every_done_slice_without_it_is_reported(self):
        docs = [slice_("a.md", "done", verified="2026-12-10 abc123 pytest: 12 passed"),
                slice_("b.md", "done"),
                slice_("c.md", "todo")]

        self.assertEqual([("b.md", "done without a verified: record")],
                         Board.unverified(docs))

    def test_a_record_without_a_date_is_reported(self):
        docs = [slice_("a.md", "done", verified="ran it, looked fine")]

        self.assertEqual([("a.md", "verified: does not start with a YYYY-MM-DD date")],
                         Board.unverified(docs))

    def test_a_card_moved_to_done_this_pass_is_judged_as_done(self):
        docs = [slice_("a.md", "done", verified="2026-12-10 abc123 ok"),
                slice_("b.md", "doing")]

        self.assertEqual([("b.md", "done without a verified: record")],
                         Board.unverified(docs, {"b.md": "done"}))

    def test_a_superpowers_plan_is_not_a_slice(self):
        docs = [slice_("a.md", "done", verified="2026-12-10 abc123 ok"),
                Board.Doc(path="p.md", kind="plan", title="p", status="done",
                          uuid=None, body="", data={"status": "done"})]

        self.assertEqual([], Board.unverified(docs))


if __name__ == "__main__":
    unittest.main()
