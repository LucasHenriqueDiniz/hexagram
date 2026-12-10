import json
import os
import shutil
import subprocess
import tempfile
import unittest

HOOK = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "hooks", "no-ai-attribution.sh")

BLOCK = 2

# The two markers the Claude Code harness actually appends, byte for byte.
TRAILER = "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
GENERATED = "🤖 Generated with [Claude Code](https://claude.com/claude-code)"


def heredoc_commit(body):
    """The shape Claude Code uses for a multi-line message."""
    return "git commit -m \"$(cat <<'EOF'\nhooks: add tests\n\n" + body + "\nEOF\n)\""


def run_hook(command, path=None):
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})
    env = dict(os.environ) if path is None else {"PATH": path}
    return subprocess.run([shutil.which("bash"), HOOK], input=payload.encode("utf-8"), env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE)


@unittest.skipUnless(shutil.which("bash") and shutil.which("jq"), "needs bash and jq")
class NoAiAttributionHookTest(unittest.TestCase):
    """A PreToolUse net under the Bash tool: a commit whose message carries AI
    attribution exits 2, which blocks the call and hands stderr to Claude.
    Anything else exits 0."""

    def assertBlocked(self, command):
        proc = run_hook(command)
        self.assertEqual(BLOCK, proc.returncode, command)
        self.assertIn("AI attribution", proc.stderr.decode("utf-8"))

    def assertPasses(self, command):
        proc = run_hook(command)
        self.assertEqual(0, proc.returncode, command)
        self.assertEqual(b"", proc.stderr)

    def test_an_inline_trailer_is_blocked(self):
        self.assertBlocked('git commit -m "hooks: add tests\n\n' + TRAILER + '"')

    def test_a_trailer_in_a_heredoc_is_blocked(self):
        self.assertBlocked(heredoc_commit(TRAILER))

    def test_the_claude_address_is_blocked_like_the_noreply_one(self):
        self.assertBlocked(heredoc_commit("Co-Authored-By: Claude <claude@anthropic.com>"))

    def test_the_generated_with_marker_is_blocked(self):
        self.assertBlocked(heredoc_commit(GENERATED))

    def test_a_message_piped_to_dash_f_is_blocked(self):
        self.assertBlocked("git commit -F - <<'EOF'\nhooks: add tests\n\n" + TRAILER + "\nEOF")

    def test_a_message_file_written_in_the_same_command_is_blocked(self):
        self.assertBlocked("cat > /tmp/msg <<'EOF'\nhooks: add tests\n\n" + GENERATED
                           + "\nEOF\ngit commit -F /tmp/msg")

    def test_a_plain_commit_passes(self):
        self.assertPasses(heredoc_commit("The body says why."))

    def test_a_human_co_author_passes(self):
        self.assertPasses(heredoc_commit("Co-Authored-By: Ana Souza <ana@example.com>"))

    def test_a_command_that_is_not_a_commit_passes_even_when_it_quotes_the_trailer(self):
        self.assertPasses('git log --grep "' + TRAILER + '"')
        self.assertPasses('gh pr create --body "' + GENERATED + '"')

    def test_without_jq_it_says_the_check_did_not_run(self):
        # PATH holds only what the hook needs before its jq guard, so jq is missing for certain.
        # The exit code is deliberately not pinned here: see the hook's guard and the testing
        # skill's "a gate that did not run fails".
        bin_dir = tempfile.mkdtemp()
        try:
            os.symlink(shutil.which("cat"), os.path.join(bin_dir, "cat"))
            proc = run_hook(heredoc_commit(TRAILER), path=bin_dir)
        finally:
            shutil.rmtree(bin_dir, ignore_errors=True)

        self.assertIn("the AI-attribution check did not run", proc.stderr.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
