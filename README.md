# RAM Queue

When several coding agents run type-checks, tests and builds at the same time, a Mac can run out of memory and freeze. RAM Queue makes those commands wait until they fit in memory. It works with Claude Code and Codex, and a menu bar app shows what runs and what waits.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/waiting.png">
  <img src="docs/waiting-light.png" width="376" alt="The menu bar list: a type-check and tests run, another type-check and lint wait for memory">
</picture>

## What it does

- **Queue:** a hook puts `ramq` in front of heavy commands such as `tsc`, `vitest`, `eslint`, `next build`, `xcodebuild` and `cargo build`. Each one starts when there is enough memory for it.
- **Measured memory:** RAM Queue measures how much memory each command uses in each repo, and uses that the next time. All worktrees of a repo share the same numbers.
- **Protection:** if memory still runs critically low, it stops the queued command that started last and tells the agent that the command did not finish.
- **Guard (optional):** when memory stays critically low for 10 seconds, the guard stops the dev server that uses the most memory. It recognizes Next.js, Vite, webpack and Storybook.

## Install

You need macOS 14 or later and Apple's command line tools (`xcode-select --install`).

```bash
git clone https://github.com/vladbabic/ram-queue.git
cd ram-queue
./install.sh
```

To install the guard too, run `./install.sh --guard`. The guard stops dev servers without asking, so leave it out if you don't want that.

Then connect the agent you use:

```bash
~/.ram-queue/ramq --connect claude
~/.ram-queue/ramq --connect codex
```

- **Claude Code:** this adds a hook to `~/.claude/settings.json` and raises the longest allowed command time to 30 minutes, so that a command can wait. Restart the sessions that are open.
- **Codex:** this adds a hook to `~/.codex/hooks.json`. Open Codex, type `/hooks` and approve it. Codex skips the hook until you do.

The old settings file is kept next to the new one, with the ending `.before-ram-queue`. It can hold API keys, so only you can read it, and `--disconnect` and `./uninstall.sh` remove it.

### Permission rules in Claude Code

The hook turns `pnpm test` into `/Users/you/.ram-queue/ramq pnpm test`, and Claude Code checks your permission rules against that new command.

- **Deny and ask rules keep working.** When a rule such as `Bash(pnpm test *)` is about a command, the hook leaves the command as it is, so Claude Code blocks it or asks you. If you then allow it, it runs outside the queue. The hook reads the rules in your settings files. It does not see rules from the command line or from your organization's server.
- **Allow rules need the new command.** To stop the questions about tests, allow `Bash(/Users/you/.ram-queue/ramq pnpm test *)` with your own user name.
- **Never allow `Bash(/Users/you/.ram-queue/ramq *)`.** `ramq` runs any command you give it, so that rule allows every command. The same goes for Codex.

## Use

You don't have to change how you work. When a command waits, the agent sees a message such as this one:

```
[ramq] waiting for memory: 2 running, 15 of 19 GB taken, this one needs about 10 GB. This is normal, do not start the command another way.
```

A command that waits for 25 minutes gives up with exit code 75 and says that it did not run.

| Command | What it does |
| --- | --- |
| `~/.ram-queue/ramq --watch` | Shows the queue live in Terminal, also over SSH |
| `~/.ram-queue/ramq --status` | Shows the queue once |
| `~/.ram-queue/ramq --log 20` | Shows the last 20 finished commands |
| `~/.ram-queue/ramq pnpm test` | Runs your own command through the queue |

## Settings

The limits follow the size of your Mac. To change one, create `~/.ram-queue/config.json`:

```json
{ "budget_gb": 16, "max_wait_s": 900 }
```

| Setting | Default | Meaning |
| --- | --- | --- |
| `budget_gb` | 60% of memory | All queued commands together |
| `job_cap_gb` | 75% of memory | A single command that uses more is stopped |
| `alone_gb` | 10% of memory | How far a command may exceed the available memory when nothing else runs |
| `critical_gb` | 3% of memory | Below this, the newest command is stopped |
| `other_gb` | 4 | Expected memory of an unknown command on its first run |
| `max_wait_s` | 1500 | How long a command waits before it gives up |
| `guard_after_s` | 10 | How long memory must be critically low before the guard acts |
| `guard_min_gb` | 2 | The guard ignores smaller dev servers |
| `vitest_workers` | half of the cores | Sets `VITEST_MAX_WORKERS` if it is not set |

New settings apply to the next command. The app and the guard read them when they start.

## What it does not do

- It does not queue what you type in Terminal yourself, unless you put `ramq` in front.
- It does not look inside your own scripts, such as `./build.sh`.
- It does not queue dev servers or watch modes, because they don't end.
- It keeps the measured memory in `/private/tmp`, so it starts learning again after a restart. The Codex sandbox can't write to the home folder.
- It has been used on one Mac so far, a Mac mini with 32 GB of memory and macOS 27. The limits for smaller Macs are estimates.

RAM Queue sends nothing over the network. Its log holds the type of each command, the repo, times and memory, but not the full command.

## Uninstall

```bash
./uninstall.sh
```

This also takes the hooks out of Claude Code and Codex, and removes the copies of their old settings.

## Development

The queue is one Python file without dependencies, [`ramq`](ramq). The app is one Swift file, [`menu/RAMQueue.swift`](menu/RAMQueue.swift). The tests need Node and take about a minute:

```bash
/usr/bin/python3 tests/test_ramq.py
```

## License

[MIT](LICENSE)
