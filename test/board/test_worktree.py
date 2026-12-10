import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from board_test_helper import Board, SYNC_PATH


def git(cwd, *args):
    subprocess.run(["git"] + list(args), cwd=cwd, check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def digest(root):
    acc = []
    for base, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d != ".git"]
        for n in sorted(names):
            p = os.path.join(base, n)
            with open(p, "rb") as fh:
                acc.append(p + hashlib.sha256(fh.read()).hexdigest())
    return "".join(sorted(acc))


@unittest.skipUnless(shutil.which("git"), "git not on PATH")
class LinkedWorktreeTest(unittest.TestCase):
    """The board is per checkout and the uuids are in tracked markdown, so a sync
    from a linked worktree must refuse before it reads or writes anything.
    Needs git and NOT kanban: the refusal happens first, so this runs in CI."""

    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp())
        self.main = os.path.join(self.dir, "repo")
        self.wt = os.path.join(self.dir, "wt")
        os.makedirs(os.path.join(self.main, "docs", "plans", "thing"))
        with open(os.path.join(self.main, "docs", "plans", "thing", "slice-01-a.md"),
                  "w", encoding="utf-8") as fh:
            fh.write("---\nstatus: todo\n---\n\n# Slice 01\n")
        git(self.main, "init", "-q")
        git(self.main, "-c", "user.email=t@t", "-c", "user.name=t",
            "add", "-A")
        git(self.main, "-c", "user.email=t@t", "-c", "user.name=t",
            "commit", "-qm", "init")
        git(self.main, "worktree", "add", "-q", self.wt, "-b", "feat")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def run_sync(self, cwd, *args):
        return subprocess.run([sys.executable, SYNC_PATH] + list(args), cwd=cwd,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def test_init_in_a_worktree_refuses_and_writes_nothing(self):
        before = digest(self.wt)

        proc = self.run_sync(self.wt, "--init", "docs", ".kanban.json", "Work", "HEX")

        self.assertEqual(3, proc.returncode)
        self.assertIn(b"linked worktree", proc.stderr)
        self.assertIn(self.main.encode("utf-8"), proc.stderr,
                      "the refusal must say where to sync from instead")
        self.assertFalse(os.path.exists(os.path.join(self.wt, ".kanban.json")),
                         "a refused --init must not create a second board")
        self.assertEqual(before, digest(self.wt), "no slice may gain a kanban: uuid")

    def test_a_plain_sync_in_a_worktree_refuses_too(self):
        proc = self.run_sync(self.wt, "docs", ".kanban.json", "Work")

        self.assertEqual(3, proc.returncode)

    def test_a_docs_root_given_by_absolute_path_is_judged_where_it_lives(self):
        # Run from the main checkout, but point at the worktree's docs.
        proc = self.run_sync(self.main, os.path.join(self.wt, "docs"),
                             os.path.join(self.wt, ".kanban.json"), "Work")

        self.assertEqual(3, proc.returncode)

    def test_the_main_checkout_is_not_a_linked_worktree(self):
        self.assertIsNone(Board.linked_worktree(os.path.join(self.main, "docs")))

    def test_the_worktree_is_detected_with_its_main_checkout(self):
        found = Board.linked_worktree(os.path.join(self.wt, "docs"))

        self.assertEqual((self.wt, self.main),
                         tuple(os.path.realpath(p) for p in found))

    def test_a_directory_outside_git_is_not_a_worktree(self):
        outside = tempfile.mkdtemp()
        try:
            self.assertIsNone(Board.linked_worktree(outside))
        finally:
            shutil.rmtree(outside, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
