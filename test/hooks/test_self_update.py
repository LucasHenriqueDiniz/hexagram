import json
import os
import shutil
import signal
import subprocess
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
HOOK = os.path.join(ROOT, "hooks", "self-update.sh")
HOOKS_JSON = os.path.join(ROOT, "hooks", "hooks.json")

CLAUDE = shutil.which("claude")
# `.invalid` never resolves, and git rewrites it to the local bare repo before any connection is
# tried, so the real CLI runs its real marketplace path with no network at all.
MARKET_URL = "https://git.invalid/hexagram.git"
PLUGIN = "hexagram@hexagram"
SETTLE_S = 60


def session_start_timeout():
    """What Claude Code allows this hook, read from the manifest rather than copied."""
    with open(HOOKS_JSON, encoding="utf-8") as fh:
        spec = json.load(fh)
    for group in spec["hooks"]["SessionStart"]:
        for hook in group["hooks"]:
            if hook["command"].endswith('/hooks/self-update.sh"'):
                return hook["timeout"]
    raise AssertionError("self-update.sh is not wired in hooks.json")


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


@unittest.skipUnless(CLAUDE and shutil.which("git") and shutil.which("bash"),
                     "needs the claude CLI, git and bash")
class SelfUpdateHookTest(unittest.TestCase):
    """SessionStart: the update runs detached, and the session start AFTER it lands is told to
    restart. Nothing else is ever said, and every path exits 0.

    The real claude CLI runs against a throwaway HOME, so the real ~/.claude is never read or
    written. The marketplace is a local bare repo standing in for GitHub: a release is a commit
    pushed to it."""

    @classmethod
    def setUpClass(cls):
        # Installing through the CLI costs two seconds, so it happens once. Every test then starts
        # from a copy at the SAME absolute paths, because the CLI records absolute install paths.
        cls.root = os.path.realpath(tempfile.mkdtemp())
        cls.home = os.path.join(cls.root, "home")
        cls.src = os.path.join(cls.root, "src")
        cls.bare = os.path.join(cls.root, "market.git")
        cls.pristine = os.path.join(cls.root, "pristine")
        cls.state = os.path.join(cls.home, ".local", "state", "hexagram")
        cls.lock = os.path.join(cls.state, "update.lock")
        cls.log_path = os.path.join(cls.state, "self-update.log")
        cls.stamp = os.path.join(cls.state, "last-update-check")

        write(os.path.join(cls.src, ".claude-plugin", "marketplace.json"), json.dumps({
            "name": "hexagram", "owner": {"name": "test"},
            "plugins": [{"name": "hexagram", "description": "test", "source": "./"}]}))
        write(os.path.join(cls.src, ".claude-plugin", "plugin.json"),
              json.dumps({"name": "hexagram", "description": "test"}))
        cls.git(cls.root, "init", "-q", "-b", "main", cls.src)
        cls.git(cls.src, "add", "-A")
        cls.git(cls.src, "commit", "-qm", "first release")
        cls.git(cls.root, "clone", "-q", "--bare", cls.src, cls.bare)
        cls.point_the_marketplace_at(cls.bare)
        cls.claude("plugin", "marketplace", "add", MARKET_URL)
        cls.claude("plugin", "install", PLUGIN)
        for name in ("home", "src", "market.git"):
            shutil.copytree(os.path.join(cls.root, name), os.path.join(cls.pristine, name),
                            symlinks=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)

    def setUp(self):
        self.groups = []
        for name in ("home", "src", "market.git"):
            shutil.rmtree(os.path.join(self.root, name), ignore_errors=True)
            shutil.copytree(os.path.join(self.pristine, name), os.path.join(self.root, name),
                            symlinks=True)

    def tearDown(self):
        # A detached update left running would write into the next test's HOME.
        for group in self.groups:
            try:
                os.killpg(group, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass  # gone already; macOS answers EPERM, not ESRCH, for a group left as zombies

    # -- the machine ----------------------------------------------------------------------------

    @classmethod
    def env(cls, **extra):
        # Built from nothing: the session running this suite exports CLAUDE_CONFIG_DIR, XDG_* and
        # friends, and any of them would send the CLI to the real config.
        return dict({"PATH": os.environ["PATH"], "HOME": cls.home,
                     "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}, **extra)

    @classmethod
    def git(cls, cwd, *args):
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t"] + list(args),
                       cwd=cwd, env=cls.env(), check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    @classmethod
    def claude(cls, *args):
        subprocess.run([CLAUDE] + list(args), cwd=cls.root, env=cls.env(), check=True,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, timeout=60)

    @classmethod
    def point_the_marketplace_at(cls, url, *extra_config):
        write(os.path.join(cls.home, ".gitconfig"),
              "".join(extra_config) + '[url "%s"]\n\tinsteadOf = %s\n' % (url, MARKET_URL))

    def release(self):
        """Publish a new version: a commit pushed to the marketplace's remote."""
        write(os.path.join(self.src, "CHANGELOG.md"), "release %f\n" % time.time())
        self.git(self.src, "add", "-A")
        self.git(self.src, "commit", "-qm", "next release")
        self.git(self.src, "push", "-q", self.bare, "main")
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.src, env=self.env(),
                              check=True, stdout=subprocess.PIPE).stdout.decode().strip()

    def installed(self):
        path = os.path.join(self.home, ".claude", "plugins", "installed_plugins.json")
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)["plugins"][PLUGIN][0]["gitCommitSha"]

    def runs(self):
        """How many background checks have started: each one heads the log with a timestamp."""
        if not os.path.exists(self.log_path):
            return 0
        with open(self.log_path, encoding="utf-8") as fh:
            return sum(1 for line in fh if line.startswith("--- "))

    def a_day_passes(self):
        then = time.time() - 25 * 3600
        os.utime(self.stamp, (then, then))

    # -- the session ----------------------------------------------------------------------------

    def hook(self, **env):
        proc = subprocess.Popen(["bash", HOOK], stdin=subprocess.DEVNULL, env=self.env(**env),
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                start_new_session=True)
        self.groups.append(proc.pid)
        try:
            out, _ = proc.communicate(timeout=session_start_timeout())
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.communicate()
            self.fail("the session start waited on the update past the hook's own timeout")
        self.assertEqual(0, proc.returncode, "the hook must never fail a session")
        return out.decode("utf-8")

    def settle(self):
        """The update runs detached; it is over when it releases its lock."""
        deadline = time.monotonic() + SETTLE_S
        while os.path.isdir(self.lock):
            if time.monotonic() > deadline:
                self.fail("the background update never released its lock")
            time.sleep(0.05)

    def start_session(self, **env):
        out = self.hook(**env)
        self.settle()
        return out

    # -- the behaviour --------------------------------------------------------------------------

    def test_with_no_update_it_says_nothing(self):
        self.assertEqual("", self.start_session())
        self.a_day_passes()

        self.assertEqual("", self.start_session())
        self.assertEqual(2, self.runs(), "both checks must have run for the silence to mean much")

    def test_an_update_is_applied_and_the_next_session_is_told_to_restart(self):
        old = self.installed()
        new = self.release()

        self.assertEqual("", self.start_session(), "this run's result is not in yet")
        self.assertEqual(new, self.installed())

        said = self.start_session()
        self.assertIn("(%s to %s)" % (old[:12], new[:12]), said)
        self.assertIn("Restart Claude Code", said)

    def test_the_restart_note_is_said_once(self):
        self.release()
        self.start_session()
        self.assertIn("Restart Claude Code", self.start_session())

        self.assertEqual("", self.start_session())

    def test_it_checks_at_most_once_a_day(self):
        self.start_session()
        new = self.release()

        self.start_session()
        self.assertNotEqual(new, self.installed(), "a second check the same day")
        self.assertEqual(1, self.runs())

        self.a_day_passes()
        self.start_session()
        self.assertEqual(new, self.installed(), "no check the next day")
        self.assertEqual(2, self.runs())

    def test_the_opt_out_disables_it(self):
        old = self.installed()
        self.release()

        self.assertEqual("", self.start_session(HEXAGRAM_NO_SELF_UPDATE="1"))
        self.assertEqual(old, self.installed())
        self.assertEqual(0, self.runs())

    def test_offline_it_stays_quiet(self):
        old = self.installed()
        self.release()
        os.rename(self.bare, self.bare + ".unreachable")

        self.assertEqual("", self.start_session())
        self.a_day_passes()
        self.assertEqual("", self.start_session())
        self.assertEqual(2, self.runs(), "both checks must have tried")
        self.assertEqual(old, self.installed())

    def test_the_session_never_waits_on_the_network(self):
        # A remote that accepts the connection and never answers, the way a captive portal or a
        # dropped route does. git hands the transport to `sleep`, which says nothing for a minute.
        self.point_the_marketplace_at("ext::sleep %d" % SETTLE_S,
                                      "[protocol \"ext\"]\n\tallow = always\n")

        self.assertEqual("", self.hook())
        self.assertTrue(os.path.isdir(self.lock), "the update should still be waiting on the remote")


if __name__ == "__main__":
    unittest.main()
