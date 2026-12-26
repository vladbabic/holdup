# Holdup

When several coding agents run type-checks, tests and builds at the same time, a Mac can run out of memory and freeze. Holdup makes those commands wait until they fit in memory. It works with Claude Code and Codex, and a menu bar app shows what runs and what waits.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/waiting.png">
  <img src="docs/waiting-light.png" width="384" alt="The menu bar app: a grid of dots shows what fills the memory. A type-check and tests run, another type-check and lint wait for memory, and an unused simulator can be stopped">
</picture>

## What it does

- **Queue:** a hook puts `holdup` in front of heavy commands such as `tsc`, `vitest`, `eslint`, `next build`, `xcodebuild` and `cargo build`. Each one starts when there is enough memory for it, in the order they came. A command that the rest of your Mac leaves no room for does not hold up the ones behind it. While your Mac is swapping, no command starts.
- **Measured memory:** Holdup measures how much memory each command uses in each repo, and expects the second highest of its last 8 runs the next time, so that one unusual run does not count. All worktrees of a repo share the same numbers.
- **Protection:** if memory still runs critically low, it stops the queued command that started last and tells the agent that the command did not finish.
- **Cleanup:** when a heavy command ends, Holdup stops the processes that it left behind, such as test workers that never quit.
- **Guard (optional):** when memory is low, or a command waits for it, the guard stops dev servers that nobody has used for 15 minutes, and shuts down iOS simulators that nobody has used for 30 minutes. When memory stays critically low for 10 seconds and nothing is unused, it stops the dev server that uses the most memory. It recognizes Next.js, Vite, webpack and Storybook.
- **Dev processes:** the menu bar app lists the dev servers, iOS simulators and Convex backends that run, and dev processes that were left behind. It marks what should be closed, and you can stop each one with a click.

## Install

You need macOS 14 or later and Apple's command line tools (`xcode-select --install`).

```bash
git clone https://github.com/vladbabic/holdup.git
cd holdup
./install.sh
```

To install the guard too, run `./install.sh --guard`. The guard stops dev servers and simulators without asking, so leave it out if you don't want that.

Then connect the agent you use:

```bash
~/.holdup/holdup --connect claude
~/.holdup/holdup --connect codex
```

- **Claude Code:** this adds a hook to `~/.claude/settings.json` and raises the longest allowed command time to 30 minutes, so that a command can wait. A command gets that much time only when it has to wait at that moment. Otherwise the agent's own time limit stays. Restart the sessions that are open.
- **Codex:** this adds a hook to `~/.codex/hooks.json`. Open Codex, type `/hooks` and approve it. Codex skips the hook until you do.

The old settings file is kept next to the new one, with the ending `.before-holdup`. It can hold API keys, so only you can read it, and `--disconnect` and `./uninstall.sh` remove it.

### Permission rules in Claude Code

The hook turns `pnpm test` into `/Users/you/.holdup/holdup pnpm test`, and Claude Code checks your permission rules against that new command.

- **Deny and ask rules keep working.** When a rule such as `Bash(pnpm test *)` is about a command, the hook leaves the command as it is, so Claude Code blocks it or asks you. If you then allow it, it runs outside the queue. The hook reads the rules in your settings files. It does not see rules from the command line or from your organization's server.
- **Allow rules need the new command.** To stop the questions about tests, allow `Bash(/Users/you/.holdup/holdup pnpm test *)` with your own user name.
- **Never allow `Bash(/Users/you/.holdup/holdup *)`.** `holdup` runs any command you give it, so that rule allows every command. The same goes for Codex.

## Use

You don't have to change how you work. When a command waits, the agent sees a message such as this one:

```
[holdup] waiting for memory: 2 running, 15 of 19 GB taken, this one needs about 10 GB. This is normal, do not start the command another way.
```

In the menu bar app, the grid is the whole memory of your Mac. From left to right:

- **macOS:** the system and its background services. You can't free this.
- **Apps:** your apps, and the coding agents.
- **Dev processes:** what is in the list with the same name below. The amber part can probably be closed.
- **Running commands:** each one has a block as big as the memory it is expected to need, and the block fills up while the command runs.
- **Free:** what new commands can get.

The first three are measured every 10 seconds. macOS compresses memory, so a dev process can take less room in the grid than the list says.

The amber dots below the grid are the next command: the bright ones are memory that it can have already, the others are what it still waits for. Hold the pointer over a line to see more about it.

Below the available memory, the app shows how much is in swap, which is memory that macOS moved to the disk. "Left from earlier" is normal: macOS leaves data there long after memory is free again. When the Mac writes more to swap, the line says "Swapping now" and the menu bar shows a yellow label. Your Mac is then short of memory and gets slow, so Holdup starts no new command until 30 seconds after it stops.

Under "Dev processes", an amber dot means that you can probably close it:

- **Unused:** it did almost nothing for 15 minutes, or 30 minutes for a simulator.
- **Left behind:** the terminal or agent that started it is gone, and it works in a Git repo or in a folder that no longer exists. Holdup finds these when they run on Node, Bun, Deno, Python, Ruby, PHP or Java. It leaves out coding agents, tmux, and services that macOS runs in the background.

"Stop" ends the process and everything that it started. Unless it is unused, the button asks "Sure?" and needs a second click. Apart from the cleanup after a heavy command, Holdup never stops something by itself because it was left behind. Look at the name first: something that you started in the background on purpose looks the same.

A command that waits for 25 minutes gives up with exit code 75 and says that it did not run. In Claude Code, a command that has to wait gets 30 minutes for the wait and the run together, whatever time limit the agent gave it.

| Command | What it does |
| --- | --- |
| `~/.holdup/holdup --watch` | Shows the queue live in Terminal, also over SSH |
| `~/.holdup/holdup --status` | Shows the queue once |
| `~/.holdup/holdup --log 20` | Shows the last 20 finished commands |
| `~/.holdup/holdup pnpm test` | Runs your own command through the queue |

## Settings

The limits follow the size of your Mac. To change one, create `~/.holdup/config.json`:

```json
{ "budget_gb": 16, "max_wait_s": 900 }
```

| Setting | Default | Meaning |
| --- | --- | --- |
| `budget_gb` | 60% of memory | All queued commands together |
| `job_cap_gb` | 75% of memory | A single command that uses more is stopped |
| `alone_gb` | 0 | How far a command may exceed the available memory when nothing else runs. More than 0 can push your apps into swap |
| `swapping_gb` | 0.1 | No command starts while the Mac wrote more than this to swap in the last 30 seconds |
| `critical_gb` | 3% of memory | Below this, the newest command is stopped |
| `other_gb` | 4 | Expected memory of an unknown command on its first run |
| `max_wait_s` | 1500 | How long a command waits before it gives up |
| `low_gb` | 10% of memory | Below this, the guard stops dev servers that nobody uses |
| `idle_s` | 900 | How long a dev server or another dev process must do almost nothing before it counts as unused |
| `simulator_idle_s` | 1800 | The same for an iOS simulator. An app that only shows a still screen counts as unused |
| `leftover_gb` | 0.1 | Processes that a heavy command left behind are stopped when together they use more than this. The app does not list smaller dev processes |
| `guard_after_s` | 10 | How long memory must be low before the guard acts |
| `guard_min_gb` | 2 | The guard ignores smaller dev servers and simulators |
| `vitest_workers` | half of the cores | Sets `VITEST_MAX_WORKERS` if it is not set |

New settings apply to the next command. The app and the guard read them when they start.

## What it does not do

- It does not queue what you type in Terminal yourself, unless you put `holdup` in front.
- It does not look inside your own scripts, such as `./build.sh`.
- It does not close your apps, and it does not clean up after your own scripts or stop background services such as the Gradle daemon.
- It does not queue dev servers or watch modes, because they don't end.
- It can't rule out swap. Your own apps can cause it, and so can a command that needs more memory than in its last runs.
- It keeps the measured memory in `/private/tmp`, so it starts learning again after a restart. The Codex sandbox can't write to the home folder.
- It has been used on one Mac so far, a Mac mini with 32 GB of memory and macOS 27. The limits for smaller Macs are estimates.

Holdup sends nothing over the network. Its log holds the type of each command, the repo, times and memory, but not the full command.

## Uninstall

```bash
./uninstall.sh
```

This also takes the hooks out of Claude Code and Codex, and removes the copies of their old settings.

## Development

The queue is one Python file without dependencies, [`holdup`](holdup). The app is one Swift file, [`menu/Holdup.swift`](menu/Holdup.swift). The tests need Node and take about a minute:

```bash
/usr/bin/python3 tests/test_holdup.py
```

## License

[MIT](LICENSE)
