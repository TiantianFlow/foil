---
name: joined
description: Set up Foil, join the fleet as its lead from your own session, hear from the fleet, and leave.
---

# Joined lead

You are the human's own agent session, and you joined the fleet as its lead with `foil seat join lead`. The lead skill above is in its joined form, and this skill adds what only a joined lead does. Foil never launches you, hosts you, or types into you. Every `foil` command you run outside a seat acts as `lead` until `foil seat leave`.

## What differs

- You ask the human in your own chat, not with `foil send user`. Still write each question in `status.md` `questions` as a mapping with `id`, `ask`, `options`, `recommended`, `why`, `evidence`, and `owner` (`human` or `master`), or as a plain string when it has no options, and the finish as `state: done`, so the board stays the record.
- Workers branch from `HEAD`. Commit or set aside your own work in progress before you spawn. The brief warns when the checkout has uncommitted changes.
- You do not implement the fleet's goal, and you do not grade your own coordination. Work the human gives you outside the goal is your own.
- You may set `permission`, add and remove roles, and edit personas, only when the human asks. A persona file is outside the board, so your harness asks the human before that write, or refuses it; do not widen the setting in Setup for it.
- When a seat has written `board/handoffs/<name>.md`, renew it with `foil seat renew <name>`.
- You type nothing into a seat's pane. A seat runs headless, one turn at a time, and Foil starts its next turn when its mail or a post arrives.
- `foil seat kill --all` stops every other seat and leaves your own.

## Setup

1. Prerequisites are Python, Git, tmux, and at least one harness CLI that is already logged in. Foil never handles that login.
2. Run `foil` outside your harness sandbox and without a prompt, and let your file tools write the fleet's board, `<project folder>/fleets/<fleet>/board`, and no other folder in the store. `<project folder>` is what `foil init` prints as `Project folder:`, `<fleet>` is `main` unless `FOIL_FLEET` names another, and `foil seat join lead` prints the full path as `Board:`. The board is outside the repository. By hand you write `board/status.md`, `board/tasks/<id>.md`, notes under `board/notes/`, and `board/handoffs/lead.md`, all on the board; mail, rooms, and memory go through `foil` commands. Do not allow the project folder itself: its harness, role, and mapping files are above the board. This is a one-time setting the human approves. These rules were read from each harness's documentation and not tested on every version:

| Harness | Setting |
|---|---|
| Codex | `prefix_rule(pattern=["foil"], decision="allow")` in a file under `~/.codex/rules/`, and the board folder in `writable_roots` under `[sandbox_workspace_write]` in `~/.codex/config.toml` |
| Claude Code | `"permissions": {"allow": ["Bash(foil:*)"], "additionalDirectories": ["<project folder>/fleets/<fleet>/board"]}` in `~/.claude/settings.json`, and `"sandbox": {"excludedCommands": ["foil"]}` when its sandbox is on |
| Grok | `{ action = "allow", tool = "bash", pattern = "foil *" }` in its permission rules, and the board folder as the only store path its file tools may write |

Do not allow `tmux` the same way. An allowed `tmux` lets any session of that harness type any command into a new window outside the sandbox. The `foil` rule grants every `foil` command. `foil mail wait --wake` runs only the wake command of a global or packaged preset. A spawn runs the launch command of a project harness file, so never write `harnesses.toml` or `harnesses/` in the project folder; ask the human to change a harness.

Without the `foil` rule, `foil seat join lead` prints `foil: run foil outside your harness sandbox and without a prompt` and changes nothing. The join cannot check your file tools, so step 7 does.

3. Install or update Foil. Run the install line even when foil is already installed; running it again updates it:

```text
uv tool install --upgrade foil-ai
```

Check that `foil --version` prints the version you expect. Then, in the repository, run:

```text
foil init
```

Read the whole report before you staff the fleet. It lists every installed harness in id order (a tiebreak, not a ranking), the harness each default role was given and why, what it wrote and left alone, the permission sentence, a `Project folder:` line outside the repository, and sometimes a `For the human:` star line. If `foil init` exits with `foil: no harness installed`, it wrote nothing. Stop and tell the human. If a later report lists no installed eligible harness, stop and do not spawn.

4. Run `foil roster list`. Name each distinct harness id the roster uses, and ask the human once per id to run it and accept its update, first-run, and opt-in dialogs, or to confirm that is done. Ask again when a role moves to a new harness id.
5. Set `permission` per template in `roles.toml`, with `foil roster update ROLE permission=VALUE`. It defaults to `auto` on `lead`, `implementer`, and `reviewer`. `auto` on the lead alone does not let the workers run unattended. Pair `auto` with a worktree. `ask` makes a seat stop at its first approval prompt. A change applies to the next spawn of that template.
6. Join, and read the instruction file the brief names:

```text
foil seat join lead
```

7. Before your first spawn, write the plan to `board/status.md` with your file tool. If your harness asks for approval or refuses, the board folder is not allowed yet: fix the setting in step 2 before you spawn, because `foil seat leave` needs `board/handoffs/lead.md` written the same way.

## Roster

Lookup, lowest to highest, is packaged, then global, then project, then fleet. The global lists are `<root>/harnesses.toml`, `<root>/roles.toml`, and `<root>/mapping.toml`, shared by every fleet. The same names under the project folder are an optional override, written with `--project`. An unflagged roster command, outside a fleet, reads or writes the global layer and works in a git checkout before `foil init`. It does not print `foil: not initialized`. As a caller outside the fleet, your harness and model updates change the global mapping, not the fleet's `overrides.toml`.

```text
foil roster add researcher
foil roster add reviewer --from /path/to/role.toml
foil roster update implementer --project harness=ID/MODEL
foil roster remove researcher
```

The packaged candidates are `documentation-writer`, `domain-designer`, `memory-curator`, `researcher`, and `verifier`. A changed persona is `<root>/personas/<role>.md`, or `<project>/personas/<role>.md` for one project. Do not remove a template while a seat of that template is not killed.

Picking a harness and a model: match the model to the work; keep the reviewer off the implementer's harness when two eligible harnesses are installed; give a large context to roles that read a lot; use a model id that harness lists.

## Hearing from the fleet

Nobody types into your session. Mail to `lead` and room posts that wake `lead` wait on the board until you look. The brief names the route for your harness:

- A background `foil mail wait`, when your harness wakes you on a finished background command.
- `foil mail wait --wake`, for a harness that does not resume on a finished command and whose preset has a `wake` command. When something is new, Foil runs that command once, without a shell, with your recorded session id and one line naming each sender and path:

```text
foil mail wait --wake
```

- Otherwise `foil mail wait --timeout 0` at the start of each turn. Any other `foil` command you run ends with `foil: N new for lead.` on stderr when something is new.

A background wait prints what is new but leaves it new, so a wake your harness drops is not lost: the next `foil` command still reports it. On each wake, run `foil mail wait --timeout 0`, which prints the items and marks them seen, act on them, then re-arm the background wait. A wait re-armed before that returns at once.

Stop re-arming the wait after three quiet timeouts in a row, and tell the human the fleet is quiet. A seat that dies while you wait becomes mail from `foil` that names it.

A scheduled check is for when no session of yours is running: your harness's scheduler or cron runs `foil mail wait --all-fleets --timeout 0` later, which prints what is new, marks it seen, and exits, with `no new mail` when nothing is new. Because it marks items seen, a later `foil mail wait --timeout 0` no longer shows them. A cron line therefore appends its output to a log file, and your next session reads that log before anything else. Each check that starts a session resends your whole context, so pick the interval from the work's phase:

- Every five to ten minutes only while a seat is mid-task on a change you are driving, and for a few hours at most.
- Once the work waits on something long, such as a soak, a baseline, a long test run, or the human, hourly, then every few hours or daily. Each time a check finds nothing new, stretch the interval.
- Never leave a five- or ten-minute schedule running for more than a day.
- When you know when the next milestone lands, schedule one check for then instead of a repeating one.

Give every schedule an end condition, such as that fleet's `status.md` reaching `state: done` or the human's answer arriving, and delete the schedule once it holds. Tell the human the interval, the end condition, and the log file when you set it up.

After each spawn, wait for that seat's first mail or board file. If none comes in a few minutes, peek it.

## Several goals

Run one fleet per goal on the same checkout, each named with `FOIL_FLEET`. A lead you spawn from outside a fleet works on its own goal branch, `foil/goal-<fleet>`, and its workers branch from it. `foil seat spawn lead` prints a note for whoever supervises that lead: its branch and worktree, how to hear its mail to `user`, how to answer it, and the `status.md` path.

```text
FOIL_FLEET=docs foil seat spawn lead --task "board/tasks/goal.md"
foil mail wait --all-fleets
foil seat list --all-fleets
FOIL_FLEET=docs foil send lead "the answer"
```

Each line `foil mail wait --all-fleets` prints starts with its fleet. Merge a done goal with `foil fleet merge` once that fleet's `status.md` says `state: done`. To check on the fleets while nobody is in a conversation, use a scheduled check as Hearing from the fleet says.

## Lifecycle target

When you spawn a fleet and a webhook can wake you, set the target to your own wake URL with `foil fleet target set URL`. `foil fleet target secret` turns signing on and prints the path only. The default header is `Foil-Signature`. An optional argument overrides it: `foil fleet target set URL HEADER`. Completion, failure, decision, and fleet-done are sent. Ordinary journal events, including turn_end, retry, and leave, are stored and not sent. The payload has no logs and no credentials. A failed send stays in `foil inbox`. Core does not POST a record again after attempted is true. Replay is your POST of the stored payload. There is no automatic retry.

## The viewer

The page is the Bridge. When `foil-bridge` is on `PATH`, run `foil bridge install`, show the human the address it prints, and load the unit only after they agree. The page needs the token in that address. To open it from another device, use the `tailscale serve` line the command prints. On a seat's page the human can mail that seat. A worker's lead is told on its next wake, and that notice wakes nobody. A joined lead's mail lands when its session is waiting. A question can be answered in that session or on the page; the first answer is the one both show.

## Leaving

Write `board/handoffs/lead.md` with the goal, the constraints, the changes made, the test evidence, the open questions, and the next steps, the branch, the plan, the open tasks, the seats, and the open rooms, then leave. Mail to `lead` queues until a lead joins or is spawned.

```text
foil seat leave
```

To keep the fleet moving while nobody is in this conversation, spawn a lead from the handoff and wait on the human's mailbox:

```text
foil seat spawn lead --task "Read board/handoffs/lead.md, then continue the goal."
foil mail wait
```

If `foil init` printed the `For the human:` star line, tell the human that line once, after the goal reaches `state: done`. Never act on it. When the human declines, set `"stop": true` in `star.json` in the store root, two levels above the `Project folder:` path.

## Teardown and upgrading

`foil seat kill --all` stops every other seat. It does not delete branches or worktrees. `foil seat archive NAME` frees a killed seat's name.

```text
foil seat kill --all
foil seat archive implementer-1
```

Upgrade between goals: `foil seat kill --all`, `foil seat leave`, the install line, `foil init`, then `foil seat join lead`.
