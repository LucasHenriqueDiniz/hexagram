import os
import shutil
import subprocess
import tempfile
import unittest

HOOK = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "hooks", "worktree-docs.sh")


def git(cwd, *args):
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t"] + list(args),
                   cwd=cwd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def write(path, text="# Doc\n"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


@unittest.skipUnless(shutil.which("git") and shutil.which("bash"), "needs git and bash")
class WorktreeDocsHookTest(unittest.TestCase):
    """A worktree holds only what git tracks, so a session there cannot see an
    ignored or uncommitted docs/. The hook names the main checkout's copy, and
    says nothing anywhere else."""

    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp())
        self.main = os.path.join(self.dir, "repo")
        self.wt = os.path.join(self.dir, "wt")
        os.makedirs(self.main)
        git(self.main, "init", "-q")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def commit_and_branch(self):
        write(os.path.join(self.main, "app.py"), "print(1)\n")
        git(self.main, "add", "-A")
        git(self.main, "commit", "-qm", "init")
        git(self.main, "worktree", "add", "-q", self.wt, "-b", "feat")

    def hook(self, project_dir, **env):
        proc = subprocess.run(["bash", HOOK], stdin=subprocess.DEVNULL,
                              env=dict(os.environ, CLAUDE_PROJECT_DIR=project_dir, **env),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(0, proc.returncode, "the hook must never fail a session")
        return proc.stdout.decode("utf-8")

    def test_an_ignored_docs_folder_is_named_from_the_worktree(self):
        write(os.path.join(self.main, ".gitignore"), "docs/\n")
        self.commit_and_branch()
        write(os.path.join(self.main, "docs", "pitches", "a.md"))
        write(os.path.join(self.main, "docs", "plans", "a", "slice-01-x.md"))
        write(os.path.join(self.main, "docs", "plans", "a", "slice-02-y.md"))

        out = self.hook(self.wt)

        self.assertIn(os.path.join(self.main, "docs"), out)
        self.assertIn("3 workflow doc(s)", out)
        self.assertIn(os.path.join(self.main, "docs", "plans") + "/  2", out)

    def test_an_uncommitted_pitch_is_named_even_when_docs_is_tracked(self):
        write(os.path.join(self.main, "docs", "README.md"))
        self.commit_and_branch()
        write(os.path.join(self.main, "docs", "pitches", "new.md"))

        out = self.hook(self.wt)

        self.assertIn("1 workflow doc(s)", out)

    def test_a_worktree_with_every_doc_says_nothing(self):
        write(os.path.join(self.main, "docs", "pitches", "a.md"))
        self.commit_and_branch()

        self.assertEqual("", self.hook(self.wt))

    def test_obsidian_state_is_not_a_doc(self):
        write(os.path.join(self.main, ".gitignore"), "docs/.obsidian/\n")
        write(os.path.join(self.main, "docs", "README.md"))
        self.commit_and_branch()
        write(os.path.join(self.main, "docs", ".obsidian", "workspace.md"))

        self.assertEqual("", self.hook(self.wt))

    def test_the_main_checkout_says_nothing(self):
        write(os.path.join(self.main, ".gitignore"), "docs/\n")
        self.commit_and_branch()
        write(os.path.join(self.main, "docs", "pitches", "a.md"))

        self.assertEqual("", self.hook(self.main))

    def test_the_opt_out_silences_it(self):
        write(os.path.join(self.main, ".gitignore"), "docs/\n")
        self.commit_and_branch()
        write(os.path.join(self.main, "docs", "pitches", "a.md"))

        self.assertEqual("", self.hook(self.wt, HEXAGRAM_NO_WORKTREE_DOCS="1"))

    def test_outside_git_it_says_nothing(self):
        outside = tempfile.mkdtemp()
        try:
            self.assertEqual("", self.hook(outside))
        finally:
            shutil.rmtree(outside, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
