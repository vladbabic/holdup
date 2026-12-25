"""Tests for RAM Queue. They need node. Run: /usr/bin/python3 tests/test_ramq.py"""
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
import time
import unittest
from unittest import mock

RAMQ = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "ramq")
sys.dont_write_bytecode = True
loader = importlib.machinery.SourceFileLoader("ramq", RAMQ)
ramq = importlib.util.module_from_spec(importlib.util.spec_from_loader("ramq", loader))
loader.exec_module(ramq)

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
    RAMQ + " npx tsc",
    "npx prettier --check a.ts",
    "npm run build-info",
]


class Finding(unittest.TestCase):
    def test_queued(self):
        for marked in QUEUED:
            plain = marked.replace("H ", "")
            with self.subTest(plain):
                self.assertEqual(ramq.rewrite(plain, "H"), marked)

    def test_left_alone(self):
        for c in LEFT_ALONE:
            with self.subTest(c):
                self.assertEqual(ramq.rewrite(c, "H"), c)

    def test_twice_is_the_same(self):
        for marked in QUEUED:
            once = ramq.rewrite(marked.replace("H ", ""), RAMQ)
            with self.subTest(marked):
                self.assertEqual(ramq.rewrite(once, RAMQ), once)

    def test_broken_shell_does_not_crash(self):
        for c in ["npx tsc '", "npx tsc \"$(", "`npx tsc", "cat <<", "$((", "(((", "npx tsc \\", "a <<E\nnpx tsc", ")", "&>", ""]:
            with self.subTest(c):
                ramq.rewrite(c, "H")

    def test_labels(self):
        for words, label in [("npx tsc", "tsc"), ("npx tsc -p server/tsconfig.json", "tsc server"),
                             ("pnpm type-check:server", "tsc:server"), ("npx vitest run a/b.test.ts", "vitest files"),
                             ("npx vitest run", "vitest"), ("npx vitest run --project=lib --project server", "vitest lib server"), ("pnpm lint:typed a.ts", "eslint:typed"),
                             ("npx turbo run build", "build"), ("pnpm build", "build"), ("npx next build", "next build")]:
            self.assertEqual(ramq.classify(words.split()), label)


class Shown(unittest.TestCase):
    def test_usual_time(self):
        v = ramq.Views()
        run = {"label": "tsc", "repo": "a", "stopped": None, "exit": 0}
        v.log = [dict(run, ran_s=900), *(dict(run, ran_s=n) for n in (40, 5, 38, 36, 42)),
                 dict(run, ran_s=3, stopped="memory"), dict(run, ran_s=2, exit=143), dict(run, ran_s=1, repo="b")]
        self.assertEqual(v.usual("tsc", "a"), 38)  # the last five, without the stopped and the ended ones
        self.assertIsNone(v.usual("eslint", "a"))

    def test_words(self):
        for label, name in (("tsc", "Type-check"), ("tsc .", "Type-check"), ("tsc:server", "Type-check (server)"), ("vitest lib", "Tests (lib)"),
                            ("next build", "Next build"), ("knip", "knip"), ("dev server", "Dev server")):
            self.assertEqual(ramq.display_name(label), name)

    def test_terminal_view_fits_a_narrow_window(self):
        long = {"id": "1", "name": "Type-check (single files)", "repo": "a-long-name-of-a-worktree-2a5183", "kind": "error",
                "note": "Took 25 min, ended with an error, and some more text", "place": "#12 in line", "ago": "25 min ago"}
        shot = {"state": "critical", "free": "0.8 of 32 GB available", "guard": False, "warning": long, "waiting": [], "recent": [long],
                "running": [dict(long, gb=11.4, share=0.5, note="longer than usual")],
                "parts": [{"name": "Commands", "share": 0.33, "text": "11.4 GB"}] * 3}
        for width in (88, 60, 50):
            lines = [re.sub(r"\033\[\d+m", "", line) for line in ramq.draw(shot, width) + ramq.draw(dict(shot, warning=None, running=[]), width)]
            self.assertLessEqual(max(map(len, lines)), width, lines)
            self.assertIn("█" * 3, lines[1])

    def test_terminal_view_ends_and_restores_the_screen(self):
        with tempfile.TemporaryDirectory() as d:
            screen, inside = pty.openpty()
            fcntl.ioctl(inside, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 60, 0, 0))
            p = subprocess.Popen([RAMQ, "--watch"], env=dict(os.environ, RAMQ_STATE=d), stdin=inside, stdout=inside,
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
    def call(self, client, **tool_input):
        body = json.dumps({"tool_name": "Bash", "tool_input": tool_input, "hook_event_name": "PreToolUse"})
        r = subprocess.run([RAMQ, "--hook", client], input=body.encode(), stdout=subprocess.PIPE)
        self.assertEqual(r.returncode, 0)
        return json.loads(r.stdout)["hookSpecificOutput"] if r.stdout else None

    def test_claude(self):
        out = self.call("claude", command="npx tsc", description="d")
        self.assertEqual(out["updatedInput"], {"command": RAMQ + " npx tsc", "description": "d", "timeout": 1800000})
        self.assertNotIn("permissionDecision", out)  # normal permission checks stay in force

    def test_claude_background(self):
        out = self.call("claude", command="npx tsc", run_in_background=True)
        self.assertNotIn("timeout", out["updatedInput"])

    def test_codex(self):
        out = self.call("codex", command="npx tsc")
        self.assertEqual(out["permissionDecision"], "deny")
        self.assertIn(RAMQ + " npx tsc", out["permissionDecisionReason"])
        self.assertIsNone(self.call("codex", command=RAMQ + " npx tsc"))

    def with_rules(self, rules, command, name="settings.json", client="claude"):
        """The hook's answer in a project with these permission rules, and without any other settings."""
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "project", ".claude"))
            with open(os.path.join(d, "project", ".claude", name), "w") as f:
                json.dump({"permissions": rules}, f)
            body = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": os.path.join(d, "project")}
            env = dict(os.environ, CLAUDE_CONFIG_DIR=os.path.join(d, "none"))
            env.pop("CLAUDE_PROJECT_DIR", None)
            r = subprocess.run([RAMQ, "--hook", client], input=json.dumps(body).encode(), stdout=subprocess.PIPE, env=env)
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

    def test_a_rule_also_counts_when_the_agent_writes_ramq_itself(self):
        out = self.with_rules({"deny": ["Bash(npx tsc *)"]}, "cd a && CI=1 %s npx tsc -b; ls" % RAMQ)
        self.assertEqual(out["updatedInput"], {"command": "cd a && CI=1 npx tsc -b; ls"})

    def test_queues_when_no_rule_is_about_the_command(self):
        for rules in ({"deny": ["Bash(rm *)", "Bash(npx tsc)", "Read(./.env)", "Bash", 5]}, {"allow": ["Bash(npx tsc *)"]},
                      {"ask": ["Bash(*)", "Bash(* --noEmit)"]}, {"deny": "Bash(npx tsc *)"}, {"deny": None}, [], None):
            with self.subTest(rules):
                out = self.with_rules(rules, "npx tsc --noEmit")
                self.assertEqual(out["updatedInput"]["command"], RAMQ + " npx tsc --noEmit")

    def test_silent(self):
        self.assertIsNone(self.call("claude", command="git status"))
        self.assertIsNone(self.call("claude", command="echo build"))


class Connect(unittest.TestCase):
    OWN = {"model": "opus", "env": {"A": "1"}, "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
        {"type": "command", "command": "my-hook"}]}], "Stop": []}}

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(prefix="ram queue ")
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "settings.json")

    def ramq(self, *args):
        env = dict(os.environ, CLAUDE_CONFIG_DIR=self.dir.name, CODEX_HOME=self.dir.name)
        return subprocess.run([RAMQ, *args], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE).returncode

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
            self.assertEqual(self.ramq("--connect", "claude"), 0)
        new = self.read()
        self.assertEqual([len(new["hooks"]["PreToolUse"]), new["env"]], [2, {"A": "1", "BASH_MAX_TIMEOUT_MS": "1800000"}])
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)
        self.assertEqual(self.read("settings.json.before-ram-queue"), self.OWN)
        self.assertEqual(self.ramq("--disconnect", "claude"), 0)
        self.assertEqual(self.read(), self.OWN)
        self.assertEqual(os.listdir(self.dir.name), ["settings.json"])  # the copy can hold API keys

    def test_the_copy_is_private(self):
        self.write(json.dumps(self.OWN))
        os.chmod(self.path, 0o644)
        self.assertEqual(self.ramq("--connect", "claude"), 0)
        self.assertEqual(os.stat(self.path + ".before-ram-queue").st_mode & 0o777, 0o600)
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o644)

    def test_new_files_are_private_from_the_first_byte(self):
        self.write(json.dumps(self.OWN))
        os.chmod(self.path, 0o600)
        with open(self.path + ".new", "w") as f:  # left behind by a run that was cut off
            f.write("old")
        modes = []
        copymode = ramq.shutil.copymode

        def spy(source, target):
            modes.extend(os.stat(self.path + end).st_mode & 0o777 for end in (".new", ".before-ram-queue"))
            copymode(source, target)

        with mock.patch.dict(os.environ, CLAUDE_CONFIG_DIR=self.dir.name), mock.patch.object(ramq.shutil, "copymode", spy), \
                mock.patch("builtins.print"):
            self.assertEqual(ramq.connect("claude"), 0)
        self.assertEqual(modes, [0o600, 0o600])

    def test_disconnect_keeps_the_copy_when_the_settings_are_gone(self):
        self.write(json.dumps(self.OWN))
        self.assertEqual(self.ramq("--connect", "claude"), 0)
        os.unlink(self.path)
        self.assertEqual(self.ramq("--disconnect", "claude"), 0)
        self.assertEqual(self.read("settings.json.before-ram-queue"), self.OWN)

    def test_the_added_command_works_in_a_shell(self):
        for client, name in (("claude", "settings.json"), ("codex", "hooks.json")):
            self.assertEqual(self.ramq("--connect", client), 0)
            command = self.read(name)["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
            body = json.dumps({"tool_name": "Bash", "tool_input": {"command": "npx tsc"}})
            out = subprocess.run(["/bin/sh", "-c", command], input=body.encode(), stdout=subprocess.PIPE).stdout
            self.assertIn(RAMQ + " npx tsc", json.dumps(json.loads(out)))

    def test_does_not_touch_a_file_it_cannot_read(self):
        for text in ('{"a": 1,} // comment', "[]", '{"hooks": null}', '{"hooks": {"PreToolUse": ["x"]}}'):
            self.write(text)
            with self.subTest(text):
                self.assertEqual(self.ramq("--connect", "claude"), 1)
                with open(self.path) as f:
                    self.assertEqual(f.read(), text)

    def test_follows_a_link(self):
        real = os.path.join(self.dir.name, "dotfiles.json")
        with open(real, "w") as f:
            f.write("{}")
        os.symlink(real, self.path)
        self.assertEqual(self.ramq("--connect", "claude"), 0)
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
        self.assertEqual(ramq.find_dev_servers(rows), [12, 20, 30, 40, 50])

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="ram-queue-test-")
        self.fake = os.path.join(self.dir, "available")
        self.available(20)
        self.started = []

    def tearDown(self):
        for p in self.started:
            for pid in ramq.tree(p.pid):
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
        ready = os.path.join(folder, "ready")
        end = time.time() + 10
        while not os.path.exists(ready) or not open(ready).read():
            self.assertLess(time.time(), end)
            time.sleep(0.05)
        return p, int(open(ready).read())

    def guard(self, after="1", state=None):
        env = dict(os.environ, RAMQ_STATE=state or os.path.join(self.dir, "state"), RAMQ_FAKE_AVAILABLE=self.fake,
                   RAMQ_GUARD_ONLY=str(os.getpid()), RAMQ_GUARD_AFTER_S=after, RAMQ_GUARD_PAUSE_S="60", RAMQ_CRITICAL_GB="1",
                   RAMQ_GUARD_MIN_GB="0.15")
        p = subprocess.Popen([RAMQ, "--guard"], env=env, stderr=subprocess.DEVNULL)
        self.started.append(p)
        return p

    def test_stops_only_the_biggest_dev_server(self):
        small, _ = self.server("small", 200)
        big, big_child = self.server("big", 400)
        other, _ = self.server("other", 600, mode="start")
        self.guard()
        time.sleep(2.5)
        self.assertIsNone(big.poll())  # there is enough memory
        self.available(0.5)
        big.wait(10)
        time.sleep(1.5)
        self.assertEqual(ramq.footprint(big_child), 0)
        self.assertIsNone(small.poll())
        self.assertIsNone(other.poll())
        with open(os.path.join(self.dir, "state", "log.jsonl")) as f:
            entry = json.loads(f.read())
        self.assertEqual((entry["label"], os.path.basename(entry["repo"])), ("dev server", "big"))

    def test_kills_one_that_does_not_end(self):
        stubborn, _ = self.server("stubborn", 300, extra="process.on('SIGTERM', () => {})")
        self.available(0.5)
        self.guard()
        self.assertEqual(stubborn.wait(15), -signal.SIGKILL)

    def test_works_when_it_cannot_write_its_state(self):
        big, _ = self.server("big", 300)
        self.available(0.5)
        self.guard(state="/no/such/folder/x")
        self.assertEqual(big.wait(15), -signal.SIGTERM)

    def test_tells_when_it_will_stop_a_server(self):
        self.server("big", 300)
        self.guard(after="30")
        beat = os.path.join(self.dir, "state", "guard")
        time.sleep(2.5)
        self.assertIsNone(ramq.read_json(beat, {})["stop_at"])
        self.available(0.5)
        time.sleep(2.5)
        self.assertAlmostEqual(ramq.read_json(beat, {})["stop_at"], time.time() + 29, delta=2)
        env = dict(os.environ, RAMQ_STATE=os.path.dirname(beat), RAMQ_FAKE_AVAILABLE=self.fake,
                   RAMQ_GUARD_ONLY=str(os.getpid()), RAMQ_GUARD_MIN_GB="0.15", RAMQ_CRITICAL_GB="1")
        stream = subprocess.Popen([RAMQ, "--json"], env=env, stdout=subprocess.PIPE)
        shot = json.loads(stream.stdout.readline())
        stream.stdout.close()
        self.assertEqual(stream.wait(5), 0)  # it ends when nobody reads it any more
        self.assertEqual((shot["state"], shot["warning"]["repo"]), ("critical", "big"))
        self.assertRegex(shot["warning"]["place"], r"\b2\d s$")
        self.available(20)
        time.sleep(2.5)
        self.assertIsNone(ramq.read_json(beat, {})["stop_at"])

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
        self.env = dict(os.environ, RAMQ_STATE=os.path.join(self.dir.name, "state"), RAMQ_FAKE_AVAILABLE=self.free,
                        RAMQ_BUDGET_GB="10", RAMQ_OTHER_GB="5", RAMQ_ALONE_GB="3", RAMQ_CRITICAL_GB="1")
        self.env.pop("RAMQ_ACTIVE", None)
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
        p = subprocess.Popen([RAMQ, *cmd], env=dict(self.env, **env), stderr=subprocess.PIPE, cwd=self.dir.name)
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
        jobs = [self.start("echo %d >>%s; sleep .6" % (i, self.log), RAMQ_BUDGET_GB="5") for i in range(4)]
        [j.wait(30) for j in jobs]
        with open(self.log) as f:
            self.assertEqual(f.read().split(), ["0", "1", "2", "3"])

    def test_waits_for_memory(self):
        self.available(1.5)  # the command needs 5
        j = self.start("exit 0")
        time.sleep(1.5)
        self.assertIsNone(j.poll())
        self.available(20)
        self.assertEqual(j.wait(10), 0)

    def test_gives_up(self):
        self.available(1)
        j = self.start("touch %s" % self.log, RAMQ_MAX_WAIT_S="1")
        self.assertEqual(j.wait(20), 75)
        self.assertIn(b"did NOT run", j.stderr.read())
        self.assertFalse(os.path.exists(self.log))

    def test_killed_owner_frees_its_place(self):
        a = self.start("", "/bin/sleep", "3", RAMQ_BUDGET_GB="5")
        b = self.start("exit 0", RAMQ_BUDGET_GB="5")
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
        p = subprocess.Popen([RAMQ, "--json"], env=self.env, stdout=subprocess.PIPE)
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

    def test_view_shows_a_command_that_gave_up(self):
        self.available(1.5)
        self.start("exit 0", RAMQ_MAX_WAIT_S="1").wait(20)
        s = self.shot()
        self.assertEqual((s["state"], s["recent"][0]["kind"]), ("calm", "gave_up"))
        self.assertFalse(os.path.exists(os.path.join(self.dir.name, "state", "history.json")))  # no memory was measured

    def test_ignores_a_state_folder_of_another_user(self):
        self.job(0, 3)
        self.start("exit 0").wait()
        state = self.env["RAMQ_STATE"]
        ramq.write_json(os.path.join(state, "guard"), {"pid": 1, "stop_at": None})
        with mock.patch.object(ramq, "STATE", state):
            mine = ramq.Views().snapshot()
            self.assertEqual((len(mine["running"]), len(mine["recent"]), mine["guard"]), (1, 1, True))
            with mock.patch.object(ramq.os, "getuid", return_value=os.getuid() + 1), mock.patch("builtins.print") as shown:
                other = ramq.Views().snapshot()
                self.assertEqual((other["running"], other["recent"], other["guard"]), ([], [], False))
                self.assertEqual(ramq.main(["--log"]), 0)
                self.assertEqual(ramq.main(["--status"]), 0)
                size = os.path.getsize(os.path.join(state, "log.jsonl"))
                ramq.Queue.log(label="x")
                self.assertRaises(PermissionError, ramq.open_state)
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
        j = self.start("%s /bin/sh -c 'exit 3'" % RAMQ, RAMQ_BUDGET_GB="5")
        self.assertEqual(j.wait(10), 3)

    def test_learns_real_memory(self):
        self.start("", "/usr/bin/python3", "-c", "import time; x=b'x'*400_000_000; time.sleep(2.5)").wait()
        with open(os.path.join(self.dir.name, "state", "history.json")) as f:
            peak = list(json.load(f).values())[0][0]
        self.assertTrue(0.35 < peak < 0.7, peak)

    def test_unusable_state_still_runs(self):
        self.assertEqual(self.start("exit 4", RAMQ_STATE="/no/such/folder/x").wait(), 4)
        self.available(1.5)
        j = self.start("exit 4", RAMQ_STATE="/no/such/folder/x")
        time.sleep(1)
        self.assertIsNone(j.poll())  # it still waits for memory
        self.available(20)
        self.assertEqual(j.wait(10), 4)


if __name__ == "__main__":
    unittest.main()
