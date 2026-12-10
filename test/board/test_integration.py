import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from board_test_helper import Board, SYNC_PATH


def has_kanban():
    return shutil.which("kanban") is not None


def cards(board, name):
    out = subprocess.check_output(["kanban", board, "card", "list", "--board", name])
    return json.loads(out.decode("utf-8"))["data"]["items"]


class IntegrationCase(unittest.TestCase):
    def setUp(self):
        if not has_kanban():
            self.skipTest("kanban not on PATH")
        self.dir = tempfile.mkdtemp()
        self.docs = os.path.join(self.dir, "docs")
        self.board = os.path.join(self.dir, ".kanban.json")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def write(self, rel, text):
        path = os.path.join(self.docs, *rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path


class SmokeTest(IntegrationCase):
    def test_a_slice_becomes_a_card_and_gets_its_uuid_back(self):
        self.write(("pitches", "thing.md"), "---\nstatus: active\n---\n\n# Pitch — Thing\n")
        slice_ = self.write(("plans", "thing", "slice-01-a.md"),
                            "---\nstatus: todo\n---\n\n# Slice 01\n")
        Board.init(self.board, "Work", "HEX")

        Board.sync(self.docs, self.board, "Work")

        with open(slice_, encoding="utf-8") as fh:
            data, _ = Board.Frontmatter.parse(fh.read())
        self.assertIsNotNone(data.get("kanban"))
        items = cards(self.board, "Work")
        self.assertEqual(1, len(items), "the pitch is an epic and gets no card")
        self.assertEqual("[thing] Slice 01", items[0]["title"])
        self.assertEqual(data["kanban"], items[0]["id"])

    def test_a_pitch_gets_no_card_and_no_uuid(self):
        # An epic is a grouping, not work. It stays in its file.
        pitch = self.write(("pitches", "thing.md"), "---\nstatus: active\n---\n\n# Pitch — Thing\n")
        Board.init(self.board, "Work", "HEX")

        Board.sync(self.docs, self.board, "Work")

        with open(pitch, encoding="utf-8") as fh:
            data, _ = Board.Frontmatter.parse(fh.read())
        self.assertIsNone(data.get("kanban"))
        self.assertEqual([], cards(self.board, "Work"))


class SinglePassTest(IntegrationCase):
    def test_one_sync_creates_every_card_and_the_next_is_a_no_op(self):
        self.write(("pitches", "alpha.md"), "---\nstatus: active\n---\n\n# Alpha\n")
        self.write(("plans", "alpha", "slice-01-a.md"), "# Slice 01\n")
        self.write(("plans", "alpha", "slice-02-b.md"), "# Slice 02\n")
        Board.init(self.board, "Work", "HEX")

        r = Board.sync(self.docs, self.board, "Work")

        self.assertEqual(2, r.created, "two slices, and no card for the epic")

        again = Board.sync(self.docs, self.board, "Work")
        self.assertEqual(0, again.created, "a second run must change nothing")
        self.assertEqual(0, again.updated)
        self.assertEqual(0, again.moved)

    def test_a_second_task_in_doing_is_refused_by_the_wip_limit(self):
        # The limit is a real column cap again, and it can be because the epic is
        # no longer holding the only slot.
        self.write(("pitches", "alpha.md"), "---\nstatus: active\n---\n\n# Alpha\n")
        self.write(("plans", "alpha", "slice-01-a.md"), "---\nstatus: doing\n---\n\n# Slice 01\n")
        Board.init(self.board, "Work", "HEX")
        Board.sync(self.docs, self.board, "Work")
        self.assertEqual(1, len(cards(self.board, "Work")))

        self.write(("plans", "alpha", "slice-02-b.md"), "---\nstatus: doing\n---\n\n# Slice 02\n")
        with self.assertRaises(Board.KanbanFailed) as caught:
            Board.sync(self.docs, self.board, "Work")
        # ⚠️ The reason must reach the message. It used to be swallowed, and the
        # rejection surfaced as the tail of a card description.
        self.assertIn("card create", str(caught.exception))


class VerifiedTest(IntegrationCase):
    def test_a_card_moved_to_done_on_the_board_is_flagged_in_the_same_sync(self):
        self.write(("plans", "alpha", "slice-01-a.md"),
                   "---\nstatus: done\nverified: 2026-12-10 abc123 pytest: 3 passed\n---\n\n# Slice 01\n")
        moved = self.write(("plans", "alpha", "slice-02-b.md"), "---\nstatus: todo\n---\n\n# Slice 02\n")
        Board.init(self.board, "Work", "HEX")
        first = Board.sync(self.docs, self.board, "Work")
        self.assertEqual([], first.unverified)

        with open(moved, encoding="utf-8") as fh:
            uuid = Board.Frontmatter.parse(fh.read())[0]["kanban"]
        os.utime(moved, (0, 0))  # the board's move must be the newer evidence
        subprocess.check_call(["kanban", self.board, "card", "update", uuid, "--status", "done"],
                              stdout=subprocess.DEVNULL)

        r = Board.sync(self.docs, self.board, "Work")

        self.assertEqual([(moved, "done without a verified: record")], r.unverified)


class BoardMoveTest(IntegrationCase):
    def column_of(self, card):
        out = subprocess.check_output(["kanban", self.board, "column", "list", "--board", "Work"])
        names = {c["id"]: c["name"] for c in json.loads(out.decode("utf-8"))["data"]["items"]}
        return names[card["column_id"]]

    def test_a_card_moved_on_the_board_settles_in_one_sync(self):
        # ⚠️ The column used to be placed by the file's OLD status, so this sync
        # wrote `done` into the file and then moved the card back to TODO -- and
        # a move rewrites the status, so the board said `todo` until the next
        # sync moved it forward again. One cycle of flapping on every board move.
        self.write(("plans", "alpha", "slice-01-a.md"), "---\nstatus: todo\n---\n\n# Slice 01\n")
        moved = self.write(("plans", "alpha", "slice-02-b.md"), "---\nstatus: todo\n---\n\n# Slice 02\n")
        Board.init(self.board, "Work", "HEX")
        Board.sync(self.docs, self.board, "Work")
        with open(moved, encoding="utf-8") as fh:
            uuid = Board.Frontmatter.parse(fh.read())[0]["kanban"]
        os.utime(moved, (0, 0))  # the board's move must be the newer evidence
        subprocess.check_call(["kanban", self.board, "card", "update", uuid, "--status", "done"],
                              stdout=subprocess.DEVNULL)

        r = Board.sync(self.docs, self.board, "Work")

        card = next(c for c in cards(self.board, "Work") if c["id"] == uuid)
        with open(moved, encoding="utf-8") as fh:
            self.assertEqual("done", Board.Frontmatter.parse(fh.read())[0]["status"])
        self.assertEqual("Complete", self.column_of(card), "the card was sent back to its old column")
        self.assertEqual("done", Board.canonical_status(card["status"]))
        self.assertEqual((1, 0), (r.written, r.moved))

        again = Board.sync(self.docs, self.board, "Work")
        self.assertEqual((0, 0, 0, 0),
                         (again.created, again.updated, again.moved, again.written),
                         "the sync after a board move must change nothing")


class RebuildTest(IntegrationCase):
    def test_deleting_the_board_and_re_syncing_reproduces_it_with_statuses(self):
        self.write(("pitches", "alpha.md"), "---\nstatus: active\n---\n\n# Alpha\n")
        self.write(("plans", "alpha", "slice-01-a.md"), "---\nstatus: done\n---\n\n# Slice 01\n")
        Board.init(self.board, "W", "HEX")
        Board.sync(self.docs, self.board, "W")

        os.remove(self.board)
        Board.init(self.board, "W", "HEX")
        r = Board.sync(self.docs, self.board, "W")

        self.assertEqual(1, r.created, "a wiped board must be re-created from the files")
        by_title = {c["title"]: Board.canonical_status(c["status"])
                    for c in cards(self.board, "W")}
        self.assertEqual("done", by_title["[alpha] Slice 01"],
                         "status must survive the rebuild")


class PrefixTest(IntegrationCase):
    def test_init_sets_the_prefix_atomically_and_numbering_stays_clean(self):
        Board.init(self.board, "Work", "HEX")
        for i in range(3):
            subprocess.run(["kanban", self.board, "card", "create", "--board", "Work",
                            "--column", "TODO", "--title", "c{}".format(i)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        nums = sorted(c["card_number"] for c in cards(self.board, "Work"))

        self.assertEqual([1, 2, 3], nums)
        self.assertEqual(len(set(nums)), len(nums),
                         "duplicate card_number means the prefix trigger was hit")


class CorruptBoardTest(unittest.TestCase):
    # The sync is immune to the upstream numbering defect only because it never
    # addresses a card by PREFIX-N. This is that claim, as a test.
    def test_reconcile_is_correct_even_with_duplicate_numbers(self):
        from datetime import datetime, timezone
        docs = [Board.Doc(path="a.md", kind="pitch", title="A", status="done",
                          uuid="u-a", body="", data={},
                          mtime=datetime.fromtimestamp(9999, timezone.utc))]
        cards_ = [{"id": "u-a", "status": "Todo", "card_number": 1,
                   "updated_at": "1970-01-01T00:00:00Z"},
                  {"id": "u-b", "status": "Todo", "card_number": 1,
                   "updated_at": "1970-01-01T00:00:00Z"}]

        ops = Board.reconcile(docs, cards_)

        self.assertEqual("u-a", next(o for o in ops if o.kind == "set_status").uuid)
        self.assertEqual(["u-b"], [o.uuid for o in ops if o.kind == "orphan"])


class GracefulAbsenceTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def digest(self, root):
        acc = []
        for base, _, names in os.walk(root):
            for n in sorted(names):
                p = os.path.join(base, n)
                with open(p, "rb") as fh:
                    acc.append(p + hashlib.sha256(fh.read()).hexdigest())
        return "".join(sorted(acc))

    def test_missing_binary_exits_127_and_touches_nothing(self):
        docs = os.path.join(self.dir, "docs", "pitches")
        os.makedirs(docs)
        with open(os.path.join(docs, "a.md"), "w", encoding="utf-8") as fh:
            fh.write("---\nstatus: active\n---\n\n# A\n")

        before = self.digest(self.dir)
        # NOT PATH="": the interpreter itself has to stay reachable. /usr/bin:/bin
        # has python3 and does not have kanban, which is exactly the state under test.
        env = dict(os.environ, PATH="/usr/bin:/bin")
        proc = subprocess.run([sys.executable, SYNC_PATH,
                               os.path.join(self.dir, "docs"),
                               os.path.join(self.dir, ".kanban.json"), "Work"],
                              env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

        self.assertEqual(127, proc.returncode)
        self.assertIn(b"cargo install kanban-cli", proc.stdout)
        self.assertEqual(before, self.digest(self.dir),
                         "a failed run must not modify the docs tree")


if __name__ == "__main__":
    unittest.main()
