"""Tests for Holdup. They need node. Run: /usr/bin/python3 tests/test_holdup.py"""
import importlib.machinery
import importlib.util
import fcntl
import json
import os
import pty
import re
import signal
import struct
import subprocess
import sys
import tempfile
import termios
import threading
import time
import unittest
from unittest import mock

HOLDUP = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "holdup")
sys.dont_write_bytecode = True
loader = importlib.machinery.SourceFileLoader("holdup", HOLDUP)
holdup = importlib.util.module_from_spec(importlib.util.spec_from_loader("holdup", loader))
loader.exec_module(holdup)

# H marks the place where the queue must be added.
QUEUED = [
    "H npx tsc --noEmit",
    "H npx tsc -p server/tsconfig.json --noEmit 2>&1 | tail -20",
    "cd /x/y && H npx tsc --noEmit | grep foo",
    "cd '/a b' && NODE_OPTIONS=--max-old-space-size=8192 H npx tsc --noEmit; echo $?",
    "H node_modules/.bin/tsc --noEmit",
    "H ./node_modules/.bin/tsc",
    "H node node_modules/@typescript/native/bin/tsc --project server --checkers 2",
    "H node --max-old-space-size=12288 node_modules/typescript/bin/tsc",
    "H pnpm type-check",
    "H pnpm type-check:server > /tmp/out 2>&1",
    "H pnpm run type-check",
    "H pnpm --dir /x exec tsc",
    "H pnpm exec vitest run --project=lib lib/a.test.ts",
    "H npx vitest run lib/a.test.ts",
    "H npx vitest@4 run",
    "H timeout 300 npx vitest run",
    "H /usr/bin/time -l npx tsc",
    "time H npx tsc",
    "H npm test",
    "H npm run test -- --watch=false",
    "H pnpm test:critical",
    "H pnpm lint:typed app/a.ts",
    "H npx eslint app",
    "H pnpm build",
    "H xcodebuild -scheme A -destination 'platform=macOS' build | tail -5",
    "H swift build -c release",
    "H swift test --filter Foo",
    "for d in a b; do (cd $d && H npx tsc --noEmit); done",
    "if H npx tsc; then echo ok; fi",
    "x=$(H npx tsc --noEmit | wc -l); echo \"$x\"",
    "echo \"errors: $(H npx tsc | grep -c error)\"",
    "H npx tsc & H npx vitest run & wait",
    "(H npx tsc) && H pnpm lint",
    "{ H npx tsc; }",
    "! H npx tsc",
    "H bash -c 'cd a && npx tsc'",
    "cat <<'E' > f\nnpx tsc\nE\nH npx vitest run",
    "ls | H xargs npx eslint",
    "# npx tsc\nH npx tsc",
    "H env CI=1 npx vitest run",
    "H npx \\\n  tsc --noEmit",
    "H pnpm exec convex codegen",
    "echo hi 2>&1; H npx tsc 2>/dev/null",
    "echo hi &>/dev/null && H npx tsc",
]
LEFT_ALONE = [
    "git commit -m 'run npx tsc'",
    "git commit -m \"npx vitest run\"",
    "grep -rn 'vitest run' .",
    "echo npx tsc",
    "npx tsc --version",
    "npx tsc --watch",
    "npx vitest --version",
    "npx vitest list",
    "cat <<'E' > doc.md\nnpx tsc\npnpm test\nE",
    "pnpm install",
    "pnpm dev",
    "pnpm convex",
    "npx convex dev",
    "npx turbo run dev",
    "npx convex deploy",
    "pnpm storybook",
    "git log -- tsc",
    "ls node_modules/.bin/tsc",
    "cat tsconfig.json",
    "xcodebuild -version",
    "xcodebuild -list",
    "swift --version",
    "swift run App",
    "cargo --version",
    "which vitest",
    "pkill -f vitest",
    "test -f package.json && echo yes",
    "[ -f tsconfig.json ] && cat tsconfig.json",
    "# npx tsc",
    "cat < tsc",
    "echo a > tsc",
    "sed -n '/test/,/build/p' file",
    "python3 -c 'print(\"npx tsc\")'",
    HOLDUP + " npx tsc",
    "npx prettier --check a.ts",
    "npm run build-info",
]


def kill_if_alive(pid):
    try:
        os.kill(pid, signal.SIGKILL)
    except OSError:
        pass


def until(happened, seconds=30):
    """Waits for something, because a busy Mac can take much longer than usual, and returns it."""
    end = time.time() + seconds
    while True:
        result = happened()
        if result:
            return result
        if time.time() > end:
            raise AssertionError("it did not happen within %d s" % seconds)
        time.sleep(0.05)


def read(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return ""


class Finding(unittest.TestCase):
    def test_queued(self):
        for marked in QUEUED:
            plain = marked.replace("H ", "")
            with self.subTest(plain):
                self.assertEqual(holdup.rewrite(plain, "H"), marked)

    def test_left_alone(self):
        for c in LEFT_ALONE:
            with self.subTest(c):
                self.assertEqual(holdup.rewrite(c, "H"), c)

    def test_twice_is_the_same(self):
        for marked in QUEUED:
            once = holdup.rewrite(marked.replace("H ", ""), HOLDUP)
            with self.subTest(marked):
                self.assertEqual(holdup.rewrite(once, HOLDUP), once)

    def test_broken_shell_does_not_crash(self):
        for c in ["npx tsc '", "npx tsc \"$(", "`npx tsc", "cat <<", "$((", "(((", "npx tsc \\", "a <<E\nnpx tsc", ")", "&>", ""]:
            with self.subTest(c):
                holdup.rewrite(c, "H")

    def test_labels(self):
        for words, label in [("npx tsc", "tsc"), ("npx tsc -p server/tsconfig.json", "tsc server"),
                             ("pnpm type-check:server", "tsc:server"), ("npx vitest run a/b.test.ts", "vitest files"),
                             ("npx vitest run", "vitest"), ("npx vitest run --project=lib --project server", "vitest lib server"), ("pnpm lint:typed a.ts", "eslint:typed"),
                             ("npx turbo run build", "build"), ("pnpm build", "build"), ("npx next build", "next build")]:
            self.assertEqual(holdup.classify(words.split()), label)


class Expected(unittest.TestCase):
    def test_one_unusual_run_does_not_count(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(holdup, "STATE", d):
            for peaks, gb in (([1, 1, 17, 1], 1.1), ([1, 17, 1, 17, 1], 18.7), ([9, 3, 4], 9.9), ([0.1] * 8, 0.5)):
                holdup.write_json(os.path.join(d, "history.json"), {"/r|tsc": peaks})
                with self.subTest(peaks):
                    self.assertAlmostEqual(holdup.expected("/r", "tsc"), gb)


class Shown(unittest.TestCase):
    def test_usual_time(self):
        v = holdup.Views()
        run = {"label": "tsc", "repo": "a", "stopped": None, "exit": 0}
        v.log = [dict(run, ran_s=900), *(dict(run, ran_s=n) for n in (40, 5, 38, 36, 42)),
                 dict(run, ran_s=3, stopped="memory"), dict(run, ran_s=2, exit=143), dict(run, ran_s=1, repo="b")]
        self.assertEqual(v.usual("tsc", "a"), 38)  # the last five, without the stopped and the ended ones
        self.assertIsNone(v.usual("eslint", "a"))

    def test_words(self):
        for label, name in (("tsc", "Type-check"), ("tsc .", "Type-check"), ("tsc:server", "Type-check (server)"), ("vitest lib", "Tests (lib)"),
                            ("next build", "Next build"), ("knip", "knip"), ("dev server", "Dev server")):
            self.assertEqual(holdup.display_name(label), name)

    def test_swapping_now(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(holdup, "STATE", d):
            swap = holdup.Swap()
            for now, written, swapping in (
                    (1000, 500, False),  # what was written before does not count
                    (1010, 500.05, False),  # macOS always writes a little
                    (1020, 500.8, True), (1039, 500.8, True), (1051, 500.8, False),
                    (1900, 560, False)):  # nobody looked for a while, such as when the Mac was asleep
                with self.subTest(now), mock.patch.object(holdup, "swap_written_gb", return_value=written):
                    self.assertEqual(swap.look(now), swapping)
            with mock.patch.object(holdup, "swap_written_gb", return_value=561):
                self.assertTrue(holdup.Swap().look(1901))  # a new command knows what the others saw
            with mock.patch.object(holdup, "swap_written_gb", return_value=562), mock.patch.object(holdup, "STATE", "/no/such/folder"):
                self.assertEqual([swap.look(1902), holdup.Swap().look(1902)], [True, False])

    def test_what_belongs_to_macos(self):
        for command, macos in (
                ("/System/Library/CoreServices/Finder.app/Contents/MacOS/Finder", True), ("/usr/libexec/replayd", True), ("/sbin/launchd", True),
                ("/private/var/run/com.apple.security.cryptexd/mnt/x", True), ("/Library/Apple/System/Library/x", True),
                ("/System/Applications/Mail.app/Contents/MacOS/Mail", False), ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", False),
                ("/System/Volumes/Preboot/Cryptexes/App/System/Applications/Safari.app/Contents/MacOS/Safari", False),
                ("/usr/local/bin/node a.js", False), ("/opt/homebrew/bin/redis-server", False), ("node /r/server.js", False)):
            with self.subTest(command):
                self.assertEqual(bool(holdup.MACOS.match(command)), macos)

    def test_parts_add_up_to_what_is_used(self):
        parts, page = holdup.Parts(), os.sysconf("SC_PAGE_SIZE")
        parts.macos, parts.others, parts.apps = 4, 4, 8
        with mock.patch.object(holdup, "vm_statistics", return_value=[0, 0, 0, 4 * holdup.GB // page]):
            for used, queue, sizes in ((20, 2, (9.6, 5.6, 2.8)),  # 20 GB of processes in 14 GB, because macOS compresses them
                                       (40, 2, (26, 8, 4)),  # there is room for all of them, and macOS uses the rest
                                       (3, 1, (2, 0, 0))):  # less than macOS holds on to, which only made-up numbers can be
                with self.subTest(used):
                    for got, size in zip(parts.split(used, queue, 4), sizes):
                        self.assertAlmostEqual(got, size)

    def test_parts_of_this_mac(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(holdup, "STATE", d):
            shot = holdup.Views().snapshot()
        sizes = {p["name"]: p["share"] * shot["total"] for p in shot["parts"]}
        self.assertEqual(list(sizes), ["macOS", "Apps", "Dev", "Commands"])
        self.assertAlmostEqual(sum(sizes.values()), shot["total"] - shot["available"], places=3)
        self.assertGreater(sizes["macOS"], 1)
        self.assertGreaterEqual(min(sizes.values()), 0)
        self.assertGreater(holdup.others_gb(), 0.2)  # WindowServer and others

    def test_swap_line(self):
        self.assertEqual([holdup.swap_line(*x) for x in ((0, False), (1.7, False), (2.4, True), (None, False), (None, True))],
                         [None, "1.7 GB in swap, left from earlier", "Swapping now, 2.4 GB in swap", None, "Swapping now"])

    def test_swap_is_what_macos_says(self):
        said = subprocess.run(["/usr/sbin/sysctl", "-n", "vm.swapusage"], stdout=subprocess.PIPE).stdout.decode()
        self.assertAlmostEqual(holdup.swap_used_gb(), float(re.search(r"used = ([\d.]+)M", said)[1]) / 1024, delta=0.5)
        said = subprocess.run(["/usr/bin/vm_stat"], stdout=subprocess.PIPE).stdout.decode()
        page, pages = (int(re.search(p, said)[1]) for p in (r"page size of (\d+)", r"Swapouts:\s+(\d+)"))
        self.assertAlmostEqual(holdup.swap_written_gb(), page * pages / holdup.GB, delta=0.5)

    def test_swapping_shows_in_the_menu_bar(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(holdup, "STATE", d), mock.patch.object(holdup, "available_gb", return_value=5), \
                mock.patch.object(holdup, "swap_used_gb", return_value=2), mock.patch.object(holdup, "swap_written_gb", side_effect=[7, 8, 9]), \
                mock.patch.object(holdup, "pressure_critical", side_effect=[False, False, True]):
            v = holdup.Views()
            shots = [v.snapshot() for _ in range(3)]
        self.assertEqual([(s["state"], s["title"], s["swapping"]) for s in shots],
                         [("calm", "5.0 GB", False), ("swapping", "5.0 GB · swapping", True), ("critical", "5.0 GB · swapping", True)])
        for s in shots:
            self.assertIn(s["swap"], [re.sub(r"\033\[\d+m", "", line) for line in holdup.draw(s, 60)])

    def test_terminal_view_fits_a_narrow_window(self):
        long = {"id": "1", "name": "Type-check (single files)", "repo": "a-long-name-of-a-worktree-2a5183", "kind": "error",
                "note": "Took 25 min, ended with an error, and some more text", "place": "#12 in line", "ago": "25 min ago"}
        shot = {"dev": [dict(long, gb=1.5, close=True), dict(long, gb=0.2, close=False)],
                "state": "critical", "free": "0.8 of 32 GB available", "swap": "Swapping now, 12 GB in swap", "swapping": True,
                "guard": False, "warning": long, "waiting": [], "recent": [long],
                "running": [dict(long, gb=11.4, share=0.5, note="longer than usual")],
                "parts": [{"name": "Commands", "share": 0.33, "text": "11.4 GB"}] * 3}
        for width in (88, 60, 50):
            lines = [re.sub(r"\033\[\d+m", "", line) for line in holdup.draw(shot, width) + holdup.draw(dict(shot, warning=None, running=[]), width)]
            self.assertLessEqual(max(map(len, lines)), width, lines)
            self.assertIn("█" * 3, lines[1])

    def test_terminal_view_ends_and_restores_the_screen(self):
        with tempfile.TemporaryDirectory() as d:
            screen, inside = pty.openpty()
            fcntl.ioctl(inside, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 60, 0, 0))
            p = subprocess.Popen([HOLDUP, "--watch"], env=dict(os.environ, HOLDUP_STATE=d), stdin=inside, stdout=inside,
                                 stderr=inside, start_new_session=True)
            os.close(inside)
            out, stop_at = b"", time.time() + 2.5
            while True:  # somebody has to read, or the program waits for the screen
                if stop_at and time.time() > stop_at:
                    p.send_signal(signal.SIGINT)
                    stop_at = None
                try:
                    part = os.read(screen, 65536)
                except OSError:
                    break
                if not part:
                    break
                out += part
            self.assertEqual(p.wait(5), 0)
            os.close(screen)
            out = out.decode()
        self.assertGreater(out.count("\033[H"), 1)
        self.assertTrue(out.endswith("\033[?25h\033[?1049l"), out[-40:])
        widest = max(len(re.sub(r"\033\[[?\d]*\w", "", line).strip("\r")) for line in re.split(r"\n|\033\[H", out))
        self.assertLessEqual(widest, 60)


class Hooks(unittest.TestCase):
    def setUp(self):
        """An empty queue of its own, so that what runs on this Mac does not change the answers."""
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.free = os.path.join(self.dir.name, "free")
        self.available(100)
        self.env = dict(os.environ, HOLDUP_STATE=os.path.join(self.dir.name, "state"), HOLDUP_FAKE_AVAILABLE=self.free,
                        HOLDUP_BUDGET_GB="10", HOLDUP_ALONE_GB="1")

    def available(self, gb):
        with open(self.free, "w") as f:
            f.write(str(gb))

    def call(self, client, **tool_input):
        body = json.dumps({"tool_name": "Bash", "tool_input": tool_input, "hook_event_name": "PreToolUse"})
        r = subprocess.run([HOLDUP, "--hook", client], input=body.encode(), stdout=subprocess.PIPE, env=self.env)
        self.assertEqual(r.returncode, 0)
        return json.loads(r.stdout)["hookSpecificOutput"] if r.stdout else None

    def test_claude(self):
        out = self.call("claude", command="npx tsc", description="d", timeout=60000)
        self.assertEqual(out["updatedInput"], {"command": HOLDUP + " npx tsc", "description": "d", "timeout": 60000})
        self.assertNotIn("permissionDecision", out)  # normal permission checks stay in force
        self.assertNotIn("timeout", self.call("claude", command="npx tsc")["updatedInput"])  # the agent's own limit stays

    def test_claude_gets_time_to_wait(self):
        self.available(2)  # a type-check is expected to need 4 GB, and 1 GB of that may come from other apps
        for given in ({"timeout": 60000}, {}):
            out = self.call("claude", command="cd a && npx tsc | tail", **given)
            self.assertEqual(out["updatedInput"]["timeout"], 1800000)
        self.available(3)
        self.assertNotIn("timeout", self.call("claude", command="npx tsc")["updatedInput"])
        self.assertEqual(self.call("claude", command="npx tsc && npx vitest run")["updatedInput"]["timeout"], 1800000)  # tests need 5

    def test_claude_background(self):
        self.available(2)
        out = self.call("claude", command="npx tsc", run_in_background=True)
        self.assertNotIn("timeout", out["updatedInput"])

    def test_codex(self):
        out = self.call("codex", command="npx tsc")
        self.assertEqual(out["permissionDecision"], "deny")
        self.assertIn(HOLDUP + " npx tsc", out["permissionDecisionReason"])
        self.assertIsNone(self.call("codex", command=HOLDUP + " npx tsc"))

    def with_rules(self, rules, command, name="settings.json", client="claude"):
        """The hook's answer in a project with these permission rules, and without any other settings."""
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "project", ".claude"))
            with open(os.path.join(d, "project", ".claude", name), "w") as f:
                json.dump({"permissions": rules}, f)
            body = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": os.path.join(d, "project")}
            env = dict(self.env, CLAUDE_CONFIG_DIR=os.path.join(d, "none"))
            env.pop("CLAUDE_PROJECT_DIR", None)
            r = subprocess.run([HOLDUP, "--hook", client], input=json.dumps(body).encode(), stdout=subprocess.PIPE, env=env)
            self.assertEqual(r.returncode, 0)
            return json.loads(r.stdout)["hookSpecificOutput"] if r.stdout else None

    def test_leaves_a_command_with_a_rule_to_claude_code(self):
        for rule, command in [("npx tsc *", "npx tsc --noEmit"), ("npx tsc *", "npx tsc"), ("npx tsc:*", "npx tsc -p a"),
                              ("npx tsc", "npx tsc"), ("npx * --noEmit", "npx tsc --noEmit"), ("pnpm test*", "pnpm test:lib"),
                              ("npx tsc *", "cd a && CI=1 timeout 60 npx  tsc -p b | tail"), ("npx tsc *", 'echo "$(npx tsc -b)"'),
                              ("xcodebuild -scheme 'A B' *", 'xcodebuild -scheme "A B" build')]:
            for kind in ("deny", "ask"):
                with self.subTest((kind, rule, command)):
                    self.assertIsNone(self.with_rules({kind: ["Bash(%s)" % rule]}, command))
        self.assertIsNone(self.with_rules({"deny": ["Bash(npx tsc *)"]}, "npx tsc", name="settings.local.json"))

    def test_a_rule_also_counts_when_the_agent_writes_holdup_itself(self):
        out = self.with_rules({"deny": ["Bash(npx tsc *)"]}, "cd a && CI=1 %s npx tsc -b; ls" % HOLDUP)
        self.assertEqual(out["updatedInput"], {"command": "cd a && CI=1 npx tsc -b; ls"})

    def test_queues_when_no_rule_is_about_the_command(self):
        for rules in ({"deny": ["Bash(rm *)", "Bash(npx tsc)", "Read(./.env)", "Bash", 5]}, {"allow": ["Bash(npx tsc *)"]},
                      {"ask": ["Bash(*)", "Bash(* --noEmit)"]}, {"deny": "Bash(npx tsc *)"}, {"deny": None}, [], None):
            with self.subTest(rules):
                out = self.with_rules(rules, "npx tsc --noEmit")
                self.assertEqual(out["updatedInput"]["command"], HOLDUP + " npx tsc --noEmit")

    def test_silent(self):
        self.assertIsNone(self.call("claude", command="git status"))
        self.assertIsNone(self.call("claude", command="echo build"))


class Connect(unittest.TestCase):
    OWN = {"model": "opus", "env": {"A": "1"}, "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
        {"type": "command", "command": "my-hook"}]}], "Stop": []}}

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(prefix="hold up ")
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "settings.json")

    def holdup(self, *args):
        env = dict(os.environ, CLAUDE_CONFIG_DIR=self.dir.name, CODEX_HOME=self.dir.name)
        return subprocess.run([HOLDUP, *args], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE).returncode

    def read(self, name="settings.json"):
        with open(os.path.join(self.dir.name, name)) as f:
            return json.load(f)

    def write(self, text):
        with open(self.path, "w") as f:
            f.write(text)

    def test_keeps_the_settings_that_were_there(self):
        self.write(json.dumps(self.OWN))
        os.chmod(self.path, 0o600)
        for _ in range(2):  # a second time adds nothing
            self.assertEqual(self.holdup("--connect", "claude"), 0)
        new = self.read()
        self.assertEqual([len(new["hooks"]["PreToolUse"]), new["env"]], [2, {"A": "1", "BASH_MAX_TIMEOUT_MS": "1800000"}])
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)
        self.assertEqual(self.read("settings.json.before-holdup"), self.OWN)
        self.assertEqual(self.holdup("--disconnect", "claude"), 0)
        self.assertEqual(self.read(), self.OWN)
        self.assertEqual(os.listdir(self.dir.name), ["settings.json"])  # the copy can hold API keys

    def test_disconnect_changes_nothing_when_it_was_not_connected(self):
        own = {"env": {"BASH_MAX_TIMEOUT_MS": "1800000"}}  # also set by a person, or by another copy of Holdup
        self.write(json.dumps(own))
        self.assertEqual(self.holdup("--disconnect", "claude"), 0)
        self.assertEqual(self.read(), own)

    def test_the_copy_is_private(self):
        self.write(json.dumps(self.OWN))
        os.chmod(self.path, 0o644)
        self.assertEqual(self.holdup("--connect", "claude"), 0)
        self.assertEqual(os.stat(self.path + ".before-holdup").st_mode & 0o777, 0o600)
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o644)

    def test_new_files_are_private_from_the_first_byte(self):
        self.write(json.dumps(self.OWN))
        os.chmod(self.path, 0o600)
        with open(self.path + ".new", "w") as f:  # left behind by a run that was cut off
            f.write("old")
        modes = []
        copymode = holdup.shutil.copymode

        def spy(source, target):
            modes.extend(os.stat(self.path + end).st_mode & 0o777 for end in (".new", ".before-holdup"))
            copymode(source, target)

        with mock.patch.dict(os.environ, CLAUDE_CONFIG_DIR=self.dir.name), mock.patch.object(holdup.shutil, "copymode", spy), \
                mock.patch("builtins.print"):
            self.assertEqual(holdup.connect("claude"), 0)
        self.assertEqual(modes, [0o600, 0o600])

    def test_disconnect_keeps_the_copy_when_the_settings_are_gone(self):
        self.write(json.dumps(self.OWN))
        self.assertEqual(self.holdup("--connect", "claude"), 0)
        os.unlink(self.path)
        self.assertEqual(self.holdup("--disconnect", "claude"), 0)
        self.assertEqual(self.read("settings.json.before-holdup"), self.OWN)

    def test_the_added_command_works_in_a_shell(self):
        for client, name in (("claude", "settings.json"), ("codex", "hooks.json")):
            self.assertEqual(self.holdup("--connect", client), 0)
            command = self.read(name)["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
            body = json.dumps({"tool_name": "Bash", "tool_input": {"command": "npx tsc"}})
            out = subprocess.run(["/bin/sh", "-c", command], input=body.encode(), stdout=subprocess.PIPE).stdout
            self.assertIn(HOLDUP + " npx tsc", json.dumps(json.loads(out)))

    def test_does_not_touch_a_file_it_cannot_read(self):
        for text in ('{"a": 1,} // comment', "[]", '{"hooks": null}', '{"hooks": {"PreToolUse": ["x"]}}'):
            self.write(text)
            with self.subTest(text):
                self.assertEqual(self.holdup("--connect", "claude"), 1)
                with open(self.path) as f:
                    self.assertEqual(f.read(), text)

    def test_follows_a_link(self):
        real = os.path.join(self.dir.name, "dotfiles.json")
        with open(real, "w") as f:
            f.write("{}")
        os.symlink(real, self.path)
        self.assertEqual(self.holdup("--connect", "claude"), 0)
        self.assertTrue(os.path.islink(self.path))
        self.assertIn("hooks", self.read("dotfiles.json"))


class Guard(unittest.TestCase):
    def test_finds_dev_servers(self):
        rows = {
            10: (1, "pnpm dev -p 3000"),
            11: (10, "sh -c next dev -p 3000"),
            12: (11, "node /r/node_modules/.bin/next dev -p 3000"),
            13: (12, "next-server (v16.4.6)"),
            14: (13, "node /r/.next/dev/build/chunks/pool_entry.js 50526"),
            20: (1, "next-server (v16.4.6)"),  # its parent is gone
            21: (20, "node /r/.next/dev/build/chunks/pool_entry.js 50527"),
            30: (1, "node /r/node_modules/.bin/../next/dist/bin/next dev"),
            40: (1, "/opt/homebrew/bin/node /r/node_modules/vite/bin/vite.js --port 5173"),
            50: (1, "node --max-old-space-size=4096 /r/node_modules/.bin/storybook dev -p 6006"),
            # none of these is a dev server
            60: (1, "node /r/node_modules/.bin/next start"),
            61: (60, "next-server (v16.4.6)"),
            62: (1, "node /r/node_modules/next/dist/bin/next build"),
            63: (1, "node /r/node_modules/vite/bin/vite.js build --watch"),
            64: (1, "node /r/node_modules/vitest/vitest.mjs run"),
            66: (1, "node /r/scripts/other.js dev"),
            67: (1, "grep next dev"),
            68: (1, "claude --resume next dev"),
            69: (1, "node /r/node_modules/typescript/bin/tsc"),
        }
        self.assertEqual(holdup.find_dev_servers(rows), [12, 20, 30, 40, 50])

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="holdup-test-")
        self.fake = os.path.join(self.dir, "available")
        self.available(20)
        self.started = []

    def tearDown(self):
        for p in self.started:
            for pid in holdup.tree(p.pid):
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
            p.wait()
        subprocess.run(["rm", "-r", self.dir])

    def available(self, gb):
        with open(self.fake + ".new", "w") as f:
            f.write(str(gb))
        os.replace(self.fake + ".new", self.fake)

    def server(self, name, mb, extra="", mode="dev"):
        """A node process with the command line of a dev server, and one child process."""
        folder = os.path.join(self.dir, name)
        os.mkdir(folder)
        with open(os.path.join(folder, "next"), "w") as f:
            f.write("%s; const b = Buffer.alloc(%d * 1e6, 1); const c = require('child_process').spawn('sleep', ['60']);"
                    "require('fs').writeFileSync('ready', String(c.pid)); setInterval(() => b.length, 1000)" % (extra, mb))
        p = subprocess.Popen(["node", "next", mode], cwd=folder)
        self.started.append(p)
        return p, int(until(lambda: read(os.path.join(folder, "ready"))))

    def guard(self, after="1", state=None):
        env = dict(os.environ, HOLDUP_STATE=state or os.path.join(self.dir, "state"), HOLDUP_FAKE_AVAILABLE=self.fake,
                   HOLDUP_GUARD_ONLY=str(os.getpid()), HOLDUP_GUARD_AFTER_S=after, HOLDUP_GUARD_PAUSE_S="60", HOLDUP_CRITICAL_GB="1",
                   HOLDUP_GUARD_MIN_GB="0.15")
        p = subprocess.Popen([HOLDUP, "--guard"], env=env, stderr=subprocess.DEVNULL)
        self.started.append(p)
        if not state:
            until(self.beat)  # from now on it knows the servers and the simulators
        return p

    def beat(self):
        return holdup.read_json(os.path.join(self.dir, "state", "guard"), {})

    def test_stops_only_the_biggest_dev_server(self):
        small, _ = self.server("small", 200)
        big, big_child = self.server("big", 400)
        other, _ = self.server("other", 600, mode="start")
        self.guard()
        time.sleep(2.5)
        self.assertIsNone(big.poll())  # there is enough memory
        self.available(0.5)
        big.wait(30)
        [entry] = until(self.logged)
        self.assertEqual(holdup.footprint(big_child), 0)
        self.assertIsNone(small.poll())
        self.assertIsNone(other.poll())
        self.assertEqual((entry["label"], os.path.basename(entry["repo"])), ("dev server", "big"))

    def test_kills_one_that_does_not_end(self):
        stubborn, _ = self.server("stubborn", 300, extra="process.on('SIGTERM', () => {})")
        self.available(0.5)
        self.guard()
        self.assertEqual(stubborn.wait(30), -signal.SIGKILL)

    def test_works_when_it_cannot_write_its_state(self):
        big, _ = self.server("big", 300)
        self.available(0.5)
        self.guard(state="/no/such/folder/x")
        self.assertEqual(big.wait(30), -signal.SIGTERM)

    def test_tells_when_it_will_stop_a_server(self):
        self.server("big", 300)
        self.guard(after="60")
        self.assertIsNone(self.beat()["stop_at"])
        low = time.time()
        self.available(0.5)
        stop_at = until(lambda: self.beat().get("stop_at"))
        self.assertTrue(low + 60 <= stop_at <= time.time() + 60, stop_at - low)
        env = dict(os.environ, HOLDUP_STATE=os.path.join(self.dir, "state"), HOLDUP_FAKE_AVAILABLE=self.fake,
                   HOLDUP_GUARD_ONLY=str(os.getpid()), HOLDUP_GUARD_MIN_GB="0.15", HOLDUP_CRITICAL_GB="1")
        stream = subprocess.Popen([HOLDUP, "--json"], env=env, stdout=subprocess.PIPE)
        shot = json.loads(stream.stdout.readline())
        stream.stdout.close()
        self.assertEqual(stream.wait(5), 0)  # it ends when nobody reads it any more
        self.assertEqual((shot["state"], shot["warning"]["repo"]), ("critical", "big"))
        self.assertRegex(shot["warning"]["place"], r"^stops in \d\d s$")
        self.assertGreater(shot["warning"]["gb"], 0.2)
        self.available(20)
        until(lambda: "stop_at" in self.beat() and not self.beat().get("stop_at"))

    def guard_early(self, **env):
        """A guard for which a server is unused after 3 s, and memory is low below 5 GB and critical below 1 GB."""
        env = dict({"HOLDUP_IDLE_S": "3", "HOLDUP_LOW_GB": "5", "HOLDUP_ALONE_GB": "0", "HOLDUP_GUARD_PAUSE_S": "2"}, **env)
        with mock.patch.dict(os.environ, env):
            return self.guard()

    def logged(self):
        return [json.loads(line) for line in read(os.path.join(self.dir, "state", "log.jsonl")).splitlines(True) if line.endswith("\n")]

    def test_low_memory_stops_only_a_server_that_nobody_uses(self):
        unused, _ = self.server("unused", 200)
        used, _ = self.server("used", 400, extra="setInterval(() => { const t = Date.now(); while (Date.now() - t < 60); }, 300)")
        self.guard_early()
        time.sleep(5)
        self.assertEqual((unused.poll(), used.poll()), (None, None))  # there is enough memory
        self.available(3)
        unused.wait(30)
        time.sleep(4)
        self.assertIsNone(used.poll())
        [entry] = self.logged()
        self.assertEqual((entry["label"], os.path.basename(entry["repo"])), ("dev server", "unused"))
        self.assertGreaterEqual(entry["idle_s"], 3)
        self.assertIn("memory was low and nobody used it", entry["stopped"])

    def test_what_counts_as_used(self):
        cpu = {10: 5.0, 20: 100.0, 21: 1.0, 22: 7.0}
        rows = {21: (20, "/x/data/Containers/Bundle/Application/1-2/My.app/My"), 22: (20, "/r/System/SpringBoard")}
        trees = {10: [10], 20: [20, 21, 22]}
        with mock.patch.multiple(holdup, my_dev_servers=lambda: [10], my_simulators=lambda: [(20, "D")], my_processes=lambda: rows,
                                 tree=trees.get, born=lambda p: 1, cpu_s=lambda p: cpu[p]):
            u = holdup.Unused()
            since = lambda: [u.seen[p]["since"] for p in (10, 20)]
            u.look(1000)
            self.assertEqual(since(), [1000, 1000])  # used when it is seen for the first time
            cpu[10] += 0.01
            cpu[22] += 1.2  # iOS on its own: 4% of a core
            u.look(1030)
            self.assertEqual(since(), [1000, 1000])
            cpu[10] += 0.3
            cpu[21] += 0.3  # one tap in the app
            u.look(1060)
            self.assertEqual(since(), [1060, 1060])
            cpu[22] += 6  # somebody uses iOS without an own app
            u.look(1090)
            self.assertEqual(since(), [1060, 1090])
            cpu[23], trees[20], rows[23] = 0.4, [20, 21, 22, 23], (20, "/x/Bundle/Application/3-4/New.app/New")
            u.look(1120)  # a new app was started
            self.assertEqual(since(), [1060, 1120])

    def test_a_short_look_does_not_take_a_hiccup_for_use(self):
        cpu = {10: 5.0}
        with mock.patch.multiple(holdup, my_dev_servers=lambda: [10], my_simulators=lambda: [], tree=lambda p: [p], born=lambda p: 1,
                                 cpu_s=lambda p: cpu[p]):
            u = holdup.Unused()
            for now in range(1000, 1200):  # the guard looks more often while memory is low
                cpu[10] += 0.007 if now % 10 == 0 else 0.0001
                u.look(now)
            self.assertEqual(u.seen[10]["since"], 1000)
            for now in range(1200, 1220):  # light use adds up, however often the guard looks
                cpu[10] += 0.02
                u.look(now)
            self.assertGreater(u.seen[10]["since"], 1200)

    def simulator(self, mb=300, shutdown="kill $(cat '%s')"):
        """A process that looks like a booted simulator, and a stand-in for simctl that can end it."""
        device = "AAAAAAAA-0000-4000-8000-%012X" % os.getpid()
        folder = os.path.join(self.dir, "CoreSimulator", "Devices", device)
        os.makedirs(folder)
        boot, pid, simctl = os.path.join(folder, "boot"), os.path.join(folder, "pid"), os.path.join(self.dir, "simctl")
        with open(boot, "w") as f:
            f.write("const b = Buffer.alloc(%d * 1e6, 1); setInterval(() => b.length, 1000)" % mb)
        with open(simctl, "w") as f:
            f.write("#!/bin/sh\necho \"$@\" >> '%s/calls'\n%s\n" % (self.dir, shutdown % pid if "%s" in shutdown else shutdown))
        os.chmod(simctl, 0o755)
        p = subprocess.Popen(["launchd_sim", boot], executable=holdup.shutil.which("node"))
        self.started.append(p)
        with open(pid, "w") as f:
            f.write(str(p.pid))
        return p, {"HOLDUP_SIMCTL": simctl, "HOLDUP_GUARD_SIMULATOR": device, "HOLDUP_SIMULATOR_IDLE_S": "3"}, device

    def calls(self):
        return read(os.path.join(self.dir, "calls")).splitlines()

    def test_low_memory_shuts_down_an_unused_simulator(self):
        sim, env, device = self.simulator()
        self.guard_early(**env)
        time.sleep(4.5)
        self.assertEqual((sim.poll(), self.calls()), (None, []))  # there is enough memory
        self.available(3)
        sim.wait(30)
        self.assertEqual(self.calls(), ["shutdown " + device])
        [entry] = until(self.logged)
        self.assertEqual((entry["label"], entry["repo"]), ("simulator", "iOS simulator"))

    def test_critical_memory_takes_an_unused_simulator_before_a_used_server(self):
        sim, env, _ = self.simulator()
        used, _ = self.server("used", 400, extra="setInterval(() => { const t = Date.now(); while (Date.now() - t < 60); }, 300)")
        self.guard_early(HOLDUP_LOW_GB="0", HOLDUP_GUARD_PAUSE_S="60", **env)
        time.sleep(4.5)
        self.available(0.5)
        sim.wait(30)
        until(self.logged)
        time.sleep(1.5)
        self.assertIsNone(used.poll())

    def test_a_simulator_that_does_not_shut_down(self):
        sim, env, _ = self.simulator(shutdown="exit 1")
        server, _ = self.server("unused", 200)
        self.guard_early(**env)
        time.sleep(4.5)
        self.available(3)
        server.wait(30)  # the next one is stopped instead
        self.assertIsNone(sim.poll())
        self.assertEqual(len(self.calls()), 1)

    def test_tests_never_see_the_real_simulators(self):
        with mock.patch.dict(os.environ, HOLDUP_FAKE_AVAILABLE=self.fake):
            self.assertEqual(holdup.my_simulators(), [])

    def waiting_command(self, need):
        env = dict(os.environ, HOLDUP_STATE=os.path.join(self.dir, "state"), HOLDUP_FAKE_AVAILABLE=self.fake,
                   HOLDUP_OTHER_GB=str(need), HOLDUP_BUDGET_GB="30", HOLDUP_ALONE_GB="0", HOLDUP_CRITICAL_GB="1")
        p = subprocess.Popen([HOLDUP, "/bin/sleep", "0"], env=env, stderr=subprocess.DEVNULL)
        self.started.append(p)
        return p

    def test_a_waiting_command_gets_the_memory_of_an_unused_server(self):
        unused, _ = self.server("unused", 300)
        self.available(8)  # not low
        self.guard_early()
        time.sleep(5)
        far = self.waiting_command(12)  # stopping the server would not be enough for this one
        time.sleep(4)
        self.assertIsNone(unused.poll())
        far.kill()
        far.wait()
        near = self.waiting_command(8.2)
        unused.wait(30)
        self.assertIsNone(near.poll())
        self.available(8.3)
        self.assertEqual(near.wait(30), 0)
        [entry] = until(lambda: [e for e in self.logged() if e["label"] == "dev server"])
        self.assertIn("a command waited for memory", entry["stopped"])

    def test_finds_what_was_left_behind(self):
        rows = {
            10: (1, "node /r/node_modules/convex/bin/main.js dev"), 11: (10, "/r/convex-local-backend --port 3210"),
            20: (1, "/bin/zsh -c npm run watch"), 21: (20, "npm run watch"), 22: (21, "node watch.js"),
            30: (1, "/Library/Frameworks/Python3.framework/Versions/3.9/Resources/Python.app/Contents/MacOS/Python serve.py"),
            40: (1, "next-server (v16.4.6)"),
            # none of these was left behind
            50: (1, "node /r/service.js"),  # macOS runs it in the background
            51: (1, "/Applications/Terminal.app/Contents/MacOS/Terminal"), 52: (51, "-zsh"), 53: (52, "node a.js"),
            54: (1, "tmux new -s work"), 55: (54, "-zsh"), 56: (55, "node a.js"),
            57: (1, "/bin/zsh -c claude"), 58: (57, "claude --resume"), 59: (58, "node mcp.js"),
            60: (1, "node /opt/homebrew/bin/codex"), 61: (1, "/Users/x/Application Support/node/thing"),
            62: (1, "/usr/bin/java -cp gradle.jar org.gradle.launcher.daemon.bootstrap.GradleDaemon"),
            63: (1, "/usr/bin/python3 -I /Users/x/.holdup/holdup pnpm test"), 64: (63, "node /r/vitest.mjs"),
            65: (1, "/bin/sh backup.sh"), 66: (65, "rsync a b"), 67: (1, "/usr/bin/log stream"),
        }
        self.assertEqual(holdup.find_leftovers(rows, {50, 51}), {10: [10, 11], 20: [20, 21, 22], 30: [30], 40: [40]})
        self.assertEqual([holdup.dev_label(rows[p][1]) for p in (10, 22, 30, 40)], ["Convex", "node watch.js", "python serve.py", "next-server (v16.4.6)"])

    def test_works_in_a_repo(self):
        inside, outside = os.path.join(self.dir, "repo", "a", "b"), os.path.join(self.dir, "other")
        os.makedirs(inside)
        os.mkdir(outside)
        self.assertFalse(holdup.in_a_repo(inside))
        os.mkdir(os.path.join(self.dir, "repo", ".git"))
        self.assertEqual([holdup.in_a_repo(f) for f in (inside, outside, "/", "", os.path.join(self.dir, "removed-worktree"))],
                         [True, False, False, False, True])

    def left_behind(self, mb=200):
        """A node process in a repo, whose parent is gone."""
        folder = os.path.join(self.dir, "shop")
        os.makedirs(os.path.join(folder, ".git"))
        with open(os.path.join(folder, "watch.js"), "w") as f:
            f.write("const b = Buffer.alloc(%d * 1e6, 1); setInterval(() => b.length, 1000)" % mb)
        out = subprocess.run(["/bin/sh", "-c", "node watch.js > /dev/null 2>&1 & echo $!"], cwd=folder, stdout=subprocess.PIPE).stdout
        self.addCleanup(kill_if_alive, int(out))
        until(lambda: holdup.footprint(int(out)) > mb * 1e6)
        return int(out)

    def listed(self, **env):
        env = dict(os.environ, HOLDUP_STATE=os.path.join(self.dir, "state"), HOLDUP_GUARD_ONLY=str(os.getpid()), **env)
        os.makedirs(env["HOLDUP_STATE"], mode=0o700, exist_ok=True)
        stream = subprocess.Popen([HOLDUP, "--json"], env=env, stdout=subprocess.PIPE)
        shot = json.loads(stream.stdout.readline())
        stream.stdout.close()
        stream.wait(5)
        return shot, lambda wanted: subprocess.run([HOLDUP, "--stop", wanted], env=env, stderr=subprocess.DEVNULL).returncode

    def test_stops_what_was_left_behind_only_when_asked(self):
        pid = self.left_behind()
        server, child = self.server("web", 200)
        shot, stop = self.listed(HOLDUP_GUARD_LEFTOVER=str(pid))
        self.assertEqual([(d["name"], d["repo"], d["close"], d["unused"]) for d in shot["dev"]],
                         [("node watch.js", "shop", True, False), ("Dev server", "web", False, False)])
        self.assertRegex(shot["dev"][0]["note"], r"^Left behind, running for \d+ s$")
        self.assertGreater(shot["dev"][0]["gb"], 0.15)
        self.assertEqual([stop(wanted) for wanted in ("%d-1" % pid, str(pid), "", "1-1")], [1, 1, 1, 1])  # not one of the list
        self.assertTrue(holdup.footprint(pid))
        self.assertEqual(stop(shot["dev"][0]["id"]), 0)
        self.assertFalse(holdup.footprint(pid))
        self.assertIsNone(server.poll())
        self.assertEqual(stop(shot["dev"][0]["id"]), 1)  # it is gone already
        waiter = threading.Thread(target=server.wait)  # so that the server does not stay as a zombie
        waiter.start()
        self.assertEqual(stop(shot["dev"][1]["id"]), 0)
        waiter.join(5)
        self.assertFalse(holdup.footprint(child))
        self.assertEqual([(e["label"], e["by"]) for e in self.logged()], [("node watch.js", "you"), ("dev server", "you")])
        shot, _ = self.listed(HOLDUP_GUARD_LEFTOVER=str(pid))
        self.assertEqual(([d["name"] for d in shot["dev"]], [e["kind"] for e in shot["recent"]]), ([], ["closed", "closed"]))

    def test_stops_a_simulator_when_asked(self):
        sim, env, device = self.simulator()
        shot, stop = self.listed(**env)
        [row] = shot["dev"]
        self.assertEqual((row["name"], row["note"], row["close"]), ("Simulator", "Checking if it is used", False))
        self.assertEqual(stop(row["id"]), 0)
        self.assertEqual(self.calls(), ["shutdown " + device])
        self.assertEqual(sim.wait(5), -signal.SIGTERM)

    def test_tells_when_a_simulator_cannot_be_stopped(self):
        _, env, _ = self.simulator(shutdown="exit 1")
        shot, stop = self.listed(**env)
        self.assertEqual((stop(shot["dev"][0]["id"]), self.logged()), (1, []))

    def test_remembers_what_is_unused_after_a_restart(self):
        cpu = {10: 5.0}
        with mock.patch.object(holdup, "STATE", self.dir), mock.patch.dict(os.environ, HOLDUP_GUARD_ONLY="1"), mock.patch.multiple(
                holdup, my_dev_servers=lambda: [10], my_simulators=lambda: [], my_processes=lambda: {10: (1, "node next dev")}, tree=lambda p: [p],
                born=lambda p: 7, started_at=lambda p: 500, footprint=lambda p: holdup.GB, folder_of=lambda p: "/r/web", cpu_s=lambda p: cpu[p]):
            def note(dev, now):
                [row] = dev.rows(now)
                return row["note"], row["unused"]
            first = holdup.DevProcesses()
            self.assertEqual(note(first, 1000), ("Checking if it is used", False))
            self.assertEqual(note(first, 1031), ("Unused for 31 s", False))
            cpu[10] += 5
            self.assertEqual(note(first, 1062), ("In use", False))
            for now in range(1100, 2000, 100):
                note(first, now)
            self.assertEqual(note(holdup.DevProcesses(), 2000), ("Unused for 16 min", True))
            self.assertEqual(note(holdup.DevProcesses(), 9000), ("Checking if it is used", False))  # nobody looked for too long
            for broken in ("[]", "{\"at\": 9000}", "{\"at\": 9000, \"seen\": {\"10\": {\"start\": 7, \"since\": 0, \"cpu\": {}}}}", "{\"at\": \"x\"}", "no json"):
                with open(os.path.join(self.dir, "dev"), "w") as f:
                    f.write(broken)
                self.assertEqual(note(holdup.DevProcesses(), 9001)[0], "Checking if it is used")

    def test_ignores_a_short_dip_and_small_servers(self):
        big, _ = self.server("big", 300)
        guard = self.guard(after="4")
        self.available(0.5)
        time.sleep(2.5)
        self.available(20)
        time.sleep(3)
        self.assertIsNone(big.poll())
        big.kill()
        big.wait()
        small, _ = self.server("small", 1)
        self.available(0.5)
        time.sleep(6.5)
        self.assertIsNone(small.poll())
        self.assertIsNone(guard.poll())


class Running(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.free = os.path.join(self.dir.name, "free")
        self.log = os.path.join(self.dir.name, "events")
        self.available(100)
        self.env = dict(os.environ, HOLDUP_STATE=os.path.join(self.dir.name, "state"), HOLDUP_FAKE_AVAILABLE=self.free,
                        HOLDUP_BUDGET_GB="10", HOLDUP_OTHER_GB="5", HOLDUP_ALONE_GB="3", HOLDUP_CRITICAL_GB="1")
        self.env.pop("HOLDUP_ACTIVE", None)
        self.started = []

    def tearDown(self):
        for p in self.started:
            if p.poll() is None:
                p.kill()
            p.wait()
            p.stderr.close()
        self.dir.cleanup()

    def available(self, gb):
        with open(self.free, "w") as f:
            f.write(str(gb))

    def start(self, script, *cmd, **env):
        """Starts a job through the queue. An unknown command is expected to need 5 GB, so two fit."""
        cmd = cmd or ("/bin/sh", "-c", script)
        p = subprocess.Popen([HOLDUP, *cmd], env=dict(self.env, **env), stderr=subprocess.PIPE, cwd=self.dir.name)
        self.started.append(p)
        time.sleep(0.25)
        return p

    def job(self, name, seconds):
        return self.start("echo + >>%s; sleep %s; echo - >>%s" % (self.log, seconds, self.log))

    def most_at_once(self):
        now = most = 0
        with open(self.log) as f:
            for line in f:
                now += 1 if line.strip() == "+" else -1
                most = max(most, now)
        return most

    def test_exit_codes(self):
        self.assertEqual(self.start("exit 0").wait(), 0)
        self.assertEqual(self.start("exit 7").wait(), 7)
        self.assertEqual(self.start("kill -9 $$").wait(), 137)
        self.assertEqual(self.start("", "/no/such/command").wait(), 127)

    def test_budget(self):
        jobs = [self.job(i, 1) for i in range(5)]
        self.assertEqual([j.wait(30) for j in jobs], [0] * 5)
        self.assertEqual(self.most_at_once(), 2)

    def test_order(self):
        jobs = [self.start("echo %d >>%s; sleep .6" % (i, self.log), HOLDUP_BUDGET_GB="5") for i in range(4)]
        [j.wait(30) for j in jobs]
        with open(self.log) as f:
            self.assertEqual(f.read().split(), ["0", "1", "2", "3"])

    def test_a_command_that_waits_for_the_others_keeps_its_place(self):
        self.start("sleep 1.5")
        self.start("echo big >>%s" % self.log, HOLDUP_OTHER_GB="8")  # 5 + 8 GB is over the budget of 10
        self.start("echo small >>%s" % self.log)  # it would fit next to the first one
        [j.wait(30) for j in self.started]
        with open(self.log) as f:
            self.assertEqual(f.read().split(), ["big", "small"])

    def test_a_command_without_room_on_the_mac_lets_the_next_one_go_first(self):
        self.available(20)
        big = self.start("exit 0", HOLDUP_OTHER_GB="30")  # no place in the queue gives it the 27 GB that it waits for
        small = self.start("exit 0")
        self.assertEqual(small.wait(10), 0)
        self.assertIsNone(big.poll())
        self.available(100)
        self.assertEqual(big.wait(10), 0)

    def limit(self, command):
        """The time limit that the hook gives a command which the agent started with a limit of 60 s."""
        body = {"tool_name": "Bash", "tool_input": {"command": command, "timeout": 60000}, "cwd": self.dir.name}
        env = dict(self.env, CLAUDE_CONFIG_DIR=os.path.join(self.dir.name, "none"))
        env.pop("CLAUDE_PROJECT_DIR", None)
        r = subprocess.run([HOLDUP, "--hook", "claude"], input=json.dumps(body).encode(), stdout=subprocess.PIPE, env=env)
        return json.loads(r.stdout)["hookSpecificOutput"]["updatedInput"]["timeout"]

    def test_hook_keeps_the_time_limit_of_the_agent_until_a_command_must_wait(self):
        self.assertEqual(self.limit("npx tsc"), 60000)
        self.job(0, 4)
        self.assertEqual(self.limit("npx tsc"), 60000)  # 5 of the 10 GB are taken, and a type-check is expected to need 4
        self.job(1, 4)
        self.assertEqual(self.limit("npx tsc"), 1800000)  # now all 10 GB are taken
        self.job(2, 0)
        self.assertEqual(self.limit("npx tsc"), 1800000)  # and one more waits
        [j.wait(30) for j in self.started]
        self.assertEqual(self.limit("npx tsc"), 60000)

    def test_hook_does_not_count_a_command_without_room_on_the_mac(self):
        self.available(20)
        self.start("exit 0", HOLDUP_OTHER_GB="30")
        self.assertEqual(self.limit("npx tsc"), 60000)  # the type-check goes first, so it does not have to wait

    def test_waits_for_memory(self):
        self.available(1.5)  # the command needs 5
        j = self.start("exit 0")
        time.sleep(1.5)
        self.assertIsNone(j.poll())
        self.available(20)
        self.assertEqual(j.wait(10), 0)

    def test_a_command_alone_waits_too_when_it_needs_more_than_is_available(self):
        self.env.pop("HOLDUP_ALONE_GB")
        self.available(4.8)  # the command needs 5
        j = self.start("exit 0")
        time.sleep(1.5)
        self.assertIsNone(j.poll())
        self.available(5.1)
        self.assertEqual(j.wait(10), 0)

    def written(self, gb):
        """Tells how much was written to swap since the Mac started."""
        self.env.update(HOLDUP_FAKE_SWAP=os.path.join(self.dir.name, "swap"), HOLDUP_SWAPPING_S="6")
        with open(self.env["HOLDUP_FAKE_SWAP"], "w") as f:
            f.write(str(gb))

    def test_nothing_starts_while_the_mac_is_swapping(self):
        self.written(500)
        end = os.path.join(self.dir.name, "end")
        runs = self.start("while [ ! -e '%s' ]; do sleep .1; done; exit 7" % end)
        time.sleep(1.2)
        self.written(500.5)
        new = self.start("exit 0")  # there is enough memory for both
        time.sleep(1)
        self.assertIsNone(new.poll())
        s = self.shot()
        self.assertEqual((s["state"], len(s["running"]), s["waiting"][0]["why"]), ("swapping", 1, "waits, the Mac is swapping"))
        self.assertEqual(self.limit("npx tsc"), 1800000)
        self.written(501)
        open(end, "w").close()
        self.assertEqual(runs.wait(10), 7)  # what runs already goes on
        self.assertIsNone(new.poll())
        self.assertEqual(new.wait(20), 0)  # nothing more was written for 6 s
        self.assertIn(b"writes to swap", new.stderr.read())
        self.assertEqual(self.limit("npx tsc"), 60000)

    def test_gives_up(self):
        self.available(1)
        j = self.start("touch %s" % self.log, HOLDUP_MAX_WAIT_S="1")
        self.assertEqual(j.wait(20), 75)
        self.assertIn(b"did NOT run", j.stderr.read())
        self.assertFalse(os.path.exists(self.log))

    def test_killed_owner_frees_its_place(self):
        a = self.start("", "/bin/sleep", "3", HOLDUP_BUDGET_GB="5")
        b = self.start("exit 0", HOLDUP_BUDGET_GB="5")
        a.send_signal(signal.SIGKILL)
        a.wait()
        time.sleep(1)
        self.assertIsNone(b.poll())  # the command of the killed owner still runs and still counts
        self.assertEqual(b.wait(10), 0)

    def test_terminated_owner_stops_its_command(self):
        a = self.start("sleep 30 & echo $! >%s; wait" % self.log)
        time.sleep(0.5)
        a.terminate()
        self.assertEqual(a.wait(15), 143)
        with open(self.log) as f:
            with self.assertRaises(ProcessLookupError):
                os.kill(int(f.read()), 0)

    def shot(self):
        p = subprocess.Popen([HOLDUP, "--json"], env=self.env, stdout=subprocess.PIPE)
        line = p.stdout.readline()
        p.stdout.close()
        p.wait(5)
        return json.loads(line)

    def test_view_shows_what_runs_and_what_waits(self):
        self.job(0, 4), self.job(1, 4), self.job(2, 0), self.job(3, 0)
        s = self.shot()
        self.assertEqual(s["state"], "waiting")
        self.assertEqual((len(s["running"]), [w["id"] for w in s["waiting"]]), (2, [str(p.pid) for p in self.started[2:]]))
        self.assertIsNone(s["running"][0]["share"])  # it never ran before
        self.assertIsNone(s["running"][0]["left"])
        self.assertEqual([r["holds"] for r in s["running"]], [5, 5])  # what it is expected to need, from the start
        self.assertAlmostEqual(s["available"] - s["room"], 10, delta=0.1)
        self.assertEqual(s["waiting"][0]["why"], "waits, commands may only take 10 GB")
        self.assertAlmostEqual(s["waiting"][0]["missing"], 5, delta=0.1)
        self.assertNotIn("why", s["waiting"][1])  # only the next one has a reason of its own

    def test_view_shows_how_much_memory_the_next_command_needs(self):
        self.available(7)
        self.job(0, 3), self.job(1, 0)
        s = self.shot()
        self.assertEqual((len(s["running"]), s["waiting"][0]["why"]), (1, "needs 3.0 GB more"))  # 5 of the 7 GB are taken
        self.assertAlmostEqual(s["waiting"][0]["missing"], 3, delta=0.1)
        self.assertAlmostEqual(s["room"], 2, delta=0.1)

    def test_view_shows_a_command_that_gave_up(self):
        self.available(1.5)
        self.start("exit 0", HOLDUP_MAX_WAIT_S="1").wait(20)
        s = self.shot()
        self.assertEqual((s["state"], s["recent"][0]["kind"]), ("calm", "gave_up"))
        self.assertFalse(os.path.exists(os.path.join(self.dir.name, "state", "history.json")))  # no memory was measured

    def leaves_behind(self, name, mb=200):
        """Runs a command that ends and leaves a process with this much memory. Returns its exit code, output and that pid."""
        program = os.path.join(self.dir.name, name)
        pid = os.path.join(self.dir.name, name + ".pid")
        with open(program, "w") as f:
            f.write("#!/bin/sh\n/usr/bin/python3 -c \"import time; x = b'x' * %d_000_000; time.sleep(60)\" $1 >/dev/null 2>&1 &\n"
                    "echo $! > '%s'\nsleep 1.8\nexit 3\n" % (mb, pid))
        os.chmod(program, 0o755)
        p = self.start("", program, "daemon" if name == "eslint" else "x")
        code, said = p.wait(20), p.stderr.read()
        with open(pid) as f:
            left = int(f.read())
        self.addCleanup(lambda: kill_if_alive(left))
        return code, said, left

    def test_stops_what_a_heavy_command_left_behind(self):
        code, said, left = self.leaves_behind("tsc")
        self.assertEqual((code, holdup.footprint(left)), (3, 0))
        self.assertIn(b"left 1 process behind", said)
        with open(os.path.join(self.env["HOLDUP_STATE"], "log.jsonl")) as f:
            self.assertEqual(json.loads(f.read())["freed_gb"], 0.2)
        self.assertIn("Freed 0.2 GB that it left behind", self.shot()["recent"][0]["note"])

    def test_leaves_the_rest_running(self):
        for name, mb in (("eslint", 200), ("my-script", 200), ("vitest", 5)):  # a daemon, not a heavy command, a small one
            with self.subTest(name):
                code, said, left = self.leaves_behind(name, mb)
                self.assertEqual((code, said), (3, b""))
                self.assertGreater(holdup.footprint(left), 0)

    def test_ignores_a_state_folder_of_another_user(self):
        self.job(0, 3)
        self.start("exit 0").wait()
        state = self.env["HOLDUP_STATE"]
        holdup.write_json(os.path.join(state, "guard"), {"pid": 1, "stop_at": None})
        with mock.patch.object(holdup, "STATE", state):
            mine = holdup.Views().snapshot()
            self.assertEqual((len(mine["running"]), len(mine["recent"]), mine["guard"]), (1, 1, True))
            with mock.patch.object(holdup.os, "getuid", return_value=os.getuid() + 1), mock.patch("builtins.print") as shown:
                other = holdup.Views().snapshot()
                self.assertEqual((other["running"], other["recent"], other["guard"]), ([], [], False))
                self.assertEqual(holdup.main(["--log"]), 0)
                self.assertEqual(holdup.main(["--status"]), 0)
                size = os.path.getsize(os.path.join(state, "log.jsonl"))
                holdup.Queue.log(label="x")
                self.assertRaises(PermissionError, holdup.open_state)
            self.assertEqual(os.path.getsize(os.path.join(state, "log.jsonl")), size)
        self.assertIn(mock.call("Nothing has finished yet."), shown.mock_calls)
        self.assertIn(mock.call("Nothing is running or waiting."), shown.mock_calls)

    def test_critical_memory_stops_the_newest_only(self):
        old = self.start("sleep 9")
        new = self.start("sleep 9")
        time.sleep(1.2)
        self.available(0.5)
        self.assertEqual(new.wait(15), 75)
        self.available(100)
        self.assertIn(b"did NOT finish", new.stderr.read())
        self.assertEqual(old.wait(20), 0)

    def test_nested_does_not_wait_for_itself(self):
        j = self.start("%s /bin/sh -c 'exit 3'" % HOLDUP, HOLDUP_BUDGET_GB="5")
        self.assertEqual(j.wait(10), 3)

    def test_learns_real_memory(self):
        self.start("", "/usr/bin/python3", "-c", "import time; x=b'x'*400_000_000; time.sleep(2.5)").wait()
        with open(os.path.join(self.dir.name, "state", "history.json")) as f:
            peak = list(json.load(f).values())[0][0]
        self.assertTrue(0.35 < peak < 0.7, peak)

    def test_unusable_state_still_runs(self):
        self.assertEqual(self.start("exit 4", HOLDUP_STATE="/no/such/folder/x").wait(), 4)
        self.available(1.5)
        j = self.start("exit 4", HOLDUP_STATE="/no/such/folder/x")
        time.sleep(1)
        self.assertIsNone(j.poll())  # it still waits for memory
        self.available(20)
        self.assertEqual(j.wait(10), 4)


if __name__ == "__main__":
    unittest.main()
