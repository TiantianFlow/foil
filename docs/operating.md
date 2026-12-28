# Operating Foil

This guide is the detailed manual behind the [README](../README.md). It covers setup, a first fleet, day-to-day operation, recovery, webhooks, upgrades, and the Bridge. The [demo](demo.md) is one scripted run from `foil init` to a merged fix; [architecture](architecture.md) explains components and data flow; [requirements](requirements.md) remains the normative source.

## Before the first fleet

You need Python 3.11+, Git, tmux 3.2+, and at least one supported, logged-in agent CLI: Claude Code, Codex, Antigravity, OpenCode, or Grok. Foil never handles that login. Each seat runs its CLI headless, one process per turn, so no seat waits on a dialog: a turn that cannot go on without a person ends, and the seat reports what it needed. Run each harness once by hand first and accept its update, first-run, and opt-in dialogs; your agent asks you to and leaves those for you.

The built-in presets are marked unverified until they have been run live against each CLI. [live-runs.md](live-runs.md) records the latest result for each harness and scenario. A global preset counts before `init`. Another CLI joins with a small preset file at `<root>/harnesses.toml` or `<root>/harnesses/<id>.toml`.

## Roles and models

Each role is a template with an ordered list of harness entries. Each entry is an id, an optional model, and an optional reasoning effort, written `id/model#effort`, and each spawn of that role takes the next entry, so a replaced lead moves on too. The other entries on a seat's harness are its fallbacks: when its model fails two turns in a row, because a plan ran out or a provider is unstable, that turn runs on the next one, on the same session, and the seat tries its own model again after 30 minutes. The lead can coordinate on a small long-context model while the architect and the requirements analyst get the strongest reasoning, implementers and verifiers can run on a fast one, and the reviewer can come from a different vendor; different training and different blind spots add a second kind of independence.

A seat can change model mid-goal: `foil seat model NAME MODEL` moves that seat, the lead included, to another model of the same CLI on the same session, from its next turn. The role list and fleet overrides are not written. Each seat uses its own CLI's login, so work spreads across subscriptions you already pay for. Foil never stores keys or logins. When a model is out of quota and another serves the same CLI, swap before `foil seat resume`; to change harness, write a handoff and use `foil seat renew NAME --harness ID/MODEL`.

The task file `board/tasks/<id>.md` is the brief, and the mail is the pointer to it. `foil seat spawn --task` writes that mail and does not write the task file. You talk to your own agent, the operator. Each goal's lead does the managing, and the operator carries its questions to you.

Every fleet can staff the whole cycle from the start: `foil init` writes `researcher`, `requirements-analyst`, `architect`, `ux-designer`, `verifier`, and `role-designer` into the global roster beside `lead`, `implementer`, and `reviewer`, and you cannot remove them. Two of them cover the work a software team does before it builds. `requirements-analyst` turns the goal into requirements a test can check, the scope, and the open questions, and `ux-designer` designs each flow a person follows, every state along it, and the exact words they see. The lead briefs them in the Explore stage for a goal that changes what people do. A small fix does not need them, and a role nobody staffs costs nothing.

When the work needs a role the roster does not have, such as a device operator or a scout, have the lead brief the `role-designer` with the need. Through the lead, it asks you a few preference questions, starts from the nearest existing role, looks for the role in an outside library of role definitions (one you name, or a published collection whose license allows reuse), adapts what fits instead of copying it, records the source and license, and hands back a draft persona: one job, its voice, what it must not do, and only the tools it uses. Have a reviewer try to break the draft. Once you approve it, write it to `<root>/personas/<role>.md` and run `foil roster add <role>`. The designer never adds a role, and the lead adds one only when you ask.

## Give the goal to your agent

The human's part is one sentence, typed into the coding agent they already use, in the repository:

```text
Install Foil from https://github.com/TiantianFlow/foil, onboard this repository with it, and start a fleet. My goal: <goal>.
```

The agent then:

- Sets `foil` to run outside its sandbox without a prompt, and lets its file tools write the fleet's board folder and nothing else in the store. This is a one-time setting you approve. `tmux` is not allowed that way, and no step needs it: nothing types into a seat. `foil mail wait --wake` runs only a global or packaged preset command. A spawn still runs what a project harness file names; that file is outside the board, and the skill also tells the agent not to write it. It installs Foil and runs `foil init`. If that command prints `foil: no harness installed`, it wrote nothing; install one of the CLIs above and run `foil init` again.
- Reads the report, runs `foil roster list`, and asks you to run each harness id once and accept its update, first-run, and opt-in prompts, or to confirm that is done. It sets each template's harness list and `permission` with `foil roster`. The shared lists are `<root>/harnesses.toml`, `<root>/roles.toml`, and `<root>/mapping.toml`. `init` writes no project `roles.toml`, `mapping.toml`, or `harnesses.toml`, and it deletes those paths. `init` writes one mapping entry per role and `permission = "auto"`. Every fleet shares those lists. `FOIL_FLEET` selects a fleet and defaults to `main`. `roster update ROLE harness=ID/MODEL,ID/MODEL` sets a role's whole list, and `model` edits a one-entry list. From inside the fleet, both write that fleet's `overrides.toml` instead, and the next spawn applies it. Each spawn of a role takes the next entry, and an edited list starts at its first entry. `auto` on the lead alone does not let the workers run unattended; [Limits](#limits) says what `auto` still does.
- Offers to install the pstack methods, an MIT-licensed set of skills for rigorous development, for each harness the roster uses, and installs only what is missing once you agree. The lead names a method in a brief, such as an adversarial review or a test-first fix, and the seat follows it.
- Commits or sets aside its own work in progress, because workers branch from `HEAD`.
- Spawns a lead with your goal in your words, `foil seat spawn lead --task "..."`. From then on it is the operator: it does not plan, staff, implement, or judge the goal. The lead does that on its own goal branch.
- Hears from the fleet with `foil mail wait`, in the background where its harness allows, and reads `board/status.md` for the lead's questions. It brings each question to you and sends your answer with `foil send lead`.
- Merges the goal with `foil fleet merge` once its `status.md` says `state: done` and you agree.

Joining the lead seat is optional. When you ask, the agent runs `foil seat join lead` and becomes the lead for a while; every fleet event then lands in its own conversation and costs its tokens. It writes `board/handoffs/lead.md`, runs `foil seat leave`, and spawns a launched lead to continue once the decision you wanted to steer is made.

An agent that was started without that sentence uses the pointer `init` prints:

```text
Read <path to the packaged operator skill>, then start a fleet. My goal: <goal>.
```

Foil itself installs nothing in your harness; the only install is the optional pstack methods, which your agent runs with your agreement. The pointer names the operator skill inside the installed package, and a join writes the lead's instruction file.

## Run it by hand

The same steps, typed yourself. Install Foil, then in the repository:

```sh
uv tool install --upgrade foil-ai
cd your-repo
foil init
foil roster list
```

Read the report and set the default templates with `foil roster`. Foil launches the lead in tmux. If `board/status.md` is already in the project folder, note its `updated` value before the next goal. Then spawn the lead with the goal:

```sh
foil seat spawn lead --task "the goal"
foil mail wait
foil seat list
foil seat peek lead
```

The lead's first prompt already carries its instructions, so a message holds only the goal or an answer. `foil mail wait` returns when the lead mails you, and leaves that mail new until `foil mail wait --timeout 0` prints it again and marks it seen. `board/status.md` in the project folder is the lead's own report, including any questions for you; answer them with `foil send lead "..."`. `foil inbox` lists what needs you in one fixed order, and `foil brief` prints each fleet's goal, state, overview state, title, now, next, latest journal lines, open questions, and stuck items. Both read the files and do not call a model. The status carries a checklist of what is done and what is left. If the file was already there, the goal is done only after `updated` changes.

When you are done, merge with `foil fleet merge` first, because a killed lead's later goal branch is not the one it merges. Then `foil seat kill --all` stops every seat and leaves branches and worktrees in place. A killed seat's name stays reserved until `foil seat archive NAME`, which frees the name and does not delete the worktree, the branch, the mailbox, or uncommitted work. `foil seat list --archived` shows the stored worktree. A leftover seat worktree is `<project folder>/worktrees/<label>`. Remove one that is clean with `git worktree remove <path>`. A dirty tree needs `--force`, and that discards uncommitted work.

## Several goals

Each goal is its own fleet on the same checkout, named with `FOIL_FLEET`. A lead spawned from outside a fleet works on a new goal branch, `foil/goal-<fleet>`, and its workers branch from it. Your agent, as the operator, can supervise several such leads, or one joined lead and launched ones beside it:

```sh
FOIL_FLEET=docs foil seat spawn lead --task "the goal for the docs fleet"
foil mail wait --all-fleets
foil seat list --all-fleets
FOIL_FLEET=docs foil send lead "the answer"
```

Each line `--all-fleets` prints starts with its fleet. Merge a done goal with `foil fleet merge` once that fleet's `status.md` says `state: done`. A dirty checkout, two fleets that change the same file, or a content conflict is one refusal, and the checkout stays as it was.

## Watching from outside

To check on the fleets while nobody is in a conversation, schedule `foil mail wait --all-fleets --timeout 0`. It prints what is new, marks it seen, and exits; with nothing new it prints `no new mail`. Pick the interval from the work's phase. Every five to ten minutes is only for a few hours while a fleet is mid-task on something you are driving. Once the work waits on something long, such as a soak, a baseline, or a long test run, check hourly, then every few hours or daily, and never leave a five- or ten-minute schedule running for more than a day. Give the schedule an end condition, such as that fleet's `status.md` reaching `state: done`, and delete it once that holds. For example, a crontab line every hour, where `REPO` is the checkout, `YOUR_PATH` is your `PATH`, and `HOME_DIR` is your home directory:

```sh
0 * * * * cd REPO && PATH=YOUR_PATH foil mail wait --all-fleets --timeout 0 >> HOME_DIR/foil-inbox.log 2>&1
```

Read that log, or give it to your agent, when you come back. An agent that schedules its own checks follows the same rule, as the operator skill ([../skills/operator.md](../skills/operator.md)) says.

To see how a fleet's work went, run `python3 scripts/board_audit.py BOARD` from a Foil checkout, where `BOARD` is the fleet's board folder, the one that holds `status.md`. It reads only task, result, and status front matter, and prints the outcomes, the pass rate of each role, the subjects that failed three or more times, the longest run of failures on one subject and on one role, the open questions, the share of subjects that passed on their first result, how many failed rounds each subject took before it passed, and how many messages you sent to seats, in all and per subject that passed. Those are the numbers to have before you let more merge without you; a revert happens in git, so the script does not count it. A subject is counted only when the lead wrote `subject` on its tasks. Run it again after a change to the skills or personas and compare. Every few weeks, give the role designer the script's output and the boards it read, and ask for a review: which roles overlap, which failure happened twice, and what to merge, narrow, retire, or turn into a check. It proposes; you decide.

## If nothing happens

Run `foil seat list`. Its state column says whether a seat is `working` (a turn is running), `idle` (waiting for mail), `paused`, or `dead`; its sixth column is the session id. Then run `foil seat peek` on that seat: the pane shows each turn's output between `foil: turn started` and `foil: turn ended` lines. A turn that fails is retried once on the same model. When the role lists another model on that CLI, a second failure in a row moves the turn there, and the fifth column shows it with `(fallback)` until the seat goes back to its own model. The last model left is retried after 30 seconds, 2 minutes, and 8 minutes; then the seat is `paused` and Foil mails the lead (or you) the reason. Fix the cause, such as a login that ran out (run that CLI once by hand), and run `foil seat resume NAME`. When a model is out of quota and the same CLI serves another, `foil seat model NAME MODEL` before the resume keeps the session on that model. A seat that dies arrives as mail from `foil` that names it, and `foil seat resume` restarts it on the same session.

## Webhooks

When you spawn a fleet and a webhook can wake you, set the target to your own wake URL with `foil fleet target set URL`. `foil fleet target secret` turns signing on and prints the path only. The default header is `Foil-Signature`, and an optional argument overrides it. Completion, failure, decision, and fleet-done are sent. Ordinary journal events, including `turn_end`, `retry`, and `leave`, are stored and not sent. The payload has no logs and no credentials. A failed send stays in `foil inbox`. Core does not POST a record again after `attempted` is true. Replay is your POST of the stored payload. There is no automatic retry.

## Update between goals

Kill first, then upgrade, then run `foil init`. From 0.4 to 0.5.4, do not resume a seat started on 0.4. `foil init` moves a project-root `board/` and `run/` under `fleets/main/` when that fleet's copies are absent or empty, and it does not read `templates/<role>.toml`. `init` writes each missing default role in `<root>/roles.toml` and one mapping row per missing role in `<root>/mapping.toml`. It writes no project `roles.toml`, `mapping.toml`, or `harnesses.toml`, and it deletes those paths. A new list uses `permission = "auto"` and omits `model`. Lessons in `memory/` and seat worktrees stay. `FOIL_FLEET` defaults to `main`.

Run `foil seat kill --all`, and `foil seat leave` if your agent is joined, once the goal is merged, run the install line again, run `foil init` in each project, then start the next fleet. A project that still has an in-repo `.foil/` from 0.3.x is killed with that old `foil` before the install line runs. A stale seat whose tmux window is already gone also counts. If that old `foil` is no longer on `PATH`, install 0.3.4 beside the current one, which does not replace it: `UV_TOOL_DIR=DIR UV_TOOL_BIN_DIR=DIR/bin uv tool install "git+https://github.com/TiantianFlow/foil.git@v0.3.4"`, then run `DIR/bin/foil seat kill --all`. With pipx: `PIPX_HOME=DIR PIPX_BIN_DIR=DIR/bin pipx install "git+https://github.com/TiantianFlow/foil.git@v0.3.4"`, then run `DIR/bin/foil seat kill --all`. Do not run `foil init` while those seats remain, and do not move that directory aside.

The previous goal's `board/status.md`, in the project folder the report prints, already says `state: done`, so note its `updated` line before the next goal starts and wait for it to change. After `foil seat kill --all`, either case can occur, so run `tmux ls`. If it lists a session, a named preset `env` variable comes from that server and is set with `tmux set-environment -g NAME VALUE` before spawn. If it says no server is running, the next spawn starts a server from your shell.

## How seats and the board work

- **You talk only to your personal agent, the operator.** The agent is the interface. It spawns the lead with `foil seat spawn lead` and your goal, from which the lead writes the mandate, and the agent hears the fleet back through webhook events, which `foil fleet target` points at an event-triggered routine. You do not sit in the fleet's chat. When the lead is blocked, or a choice needs a decision, it comes back through that same agent, and the agent asks you. Foil does not launch the personal agent or type into it.
- **The lead decides for one goal.** It runs the goal through the development cycle: it frames each decision, gives each piece of work to a seat, chooses among the results by their evidence, and integrates them on its goal branch. It writes no design, code, or research itself. A goal moves through explore, decide, implement, and challenge and integrate; a small task skips straight to implement. `foil seat spawn lead` starts a lead in tmux. It hears from the other seats through mail and rooms, and it sends a decision or a blocked state back to the personal agent.
- **Implementers and reviewers run headless.** Agent CLIs run in tmux windows, one process per turn, each started with its role's instructions. A launched lead always gets a goal worktree and branch; another seat gets its own worktree and branch only when its template has `worktree` set, as the default implementer template does. Every seat starts clean and sees only its role and its task; the reviewer never saw the implementer's reasoning, only the result, so it checks the work instead of the story.
- **The board is plain files.** Mail, room threads, notes, and `status.md` live in the project folder `foil init` prints. That folder is outside the repository. Seats read mail with `foil mail` and other board files, including room threads, with `foil board`.
- **Messages are files.** `foil send` writes one mail file for one recipient. `foil post` writes one room file for that room's members and the seats it names as `@name`, except a member whose last file there is a decline. The lead opens a room, changes its members, and closes it; a worker only replies. A seat's runner starts its next turn when mail or a post for it arrives, and that turn's prompt lists the new files. `foil fleet pause` stops every runner in that fleet from starting a turn, including a new seat's first turn, and queues the mail until `foil fleet resume`. A turn already running finishes.
- **Launched and joined leads are two ways in.** A lead Foil launches in tmux answers you with `foil send user`, which you read with `foil mail list` or `foil mail wait`. A joined lead is your own agent session; `foil seat join lead` makes it the lead without a separate conversation, and every fleet event then costs that session's tokens, so it joins only when you want to steer and leaves afterwards. In both cases, nothing is typed into a window.
- **The master and the Bridge sit above the fleet.** `foil master start` runs one master for this machine, above every fleet. You and a lead mail it with `foil send master`. It proposes; it does not merge, kill, or archive. It runs no daemon of its own and never interprets what is on a seat's screen. The Bridge is the page described below.
- **Sessions and files persist.** Mail, tasks, status, and lessons are plain files, and the work lands on ordinary Git branches. They survive a dead tmux session or a reboot, and `foil seat resume` brings the seats back. A seat near a full context, or at a milestone, writes a handoff, and `foil seat renew` continues it in a fresh session with the same name, worktree, and branch. Close your terminal and the fleet keeps working; reattach with tmux. This works on Linux or macOS, locally or over SSH on a remote machine.

## Bridge preview

The Bridge is an optional separate package, not published on PyPI, and installed from this repository's `addons/bridge` subdirectory. It serves one local page on `127.0.0.1`. The home is one row per goal: waiting for you, stopped, unclear, moving, waiting on others, or finished, with the reason under the row. A long question stays short until you open it. Conversation, answers, and fleet controls stay on that page. It has not been exercised beyond the automated browser tests.

## Limits

Foil is cooperative protection for seats that follow instructions. It is not isolation from a hostile process. A seat's identity is the `FOIL_SEAT_ID` environment variable Foil sets when it launches that seat. There is no flag a seat can pass to claim another seat. Anything you can do on this machine, a process running as you can do too.

Each seat's git runs Foil's `pre-commit` and `pre-push` hooks, set only in that seat's environment, before your repository's own hooks. They refuse a commit outside the seat's worktree, a push of a commit authored with your git email (unless it is a noreply address), and a commit or push that adds your home directory path, this machine's hostname, that email, or a token. A seat also cannot push or delete a tag, delete a branch or other ref the remote already has, mirror-push, or rewrite history it already pushed. To keep paths that only you change, such as release workflows or a license, list them in `protected.txt` in the project folder, one pattern per line; a line ending in `/` covers a whole folder. A seat's commit or push that touches one is refused. The checks are best effort, and a seat could skip them with `--no-verify`. Review what a seat pushes. While commit attribution is on, a launched seat's commit in the project repository also gets `Co-authored-by: Foil <177855728+TiantianFlow@users.noreply.github.com>`. To turn that off, set `"stop": true` in `attribution.json` in the store root.

Templates default to `permission = "auto"`. An omitted permission runs the seat unattended. Setting `permission = "ask"` adds no flag: a headless turn then refuses any action that needs approval, and the seat reports what it needed. Setting `permission = "auto"` inserts that preset's auto flags. For Claude, those flags are `--permission-mode` and `auto`. For Codex, `auto` is `--dangerously-bypass-approvals-and-sandbox`, which also turns off Codex's own sandbox. Claude Code's auto mode can still refuse some commands. That seat is still you.

Foil never interprets what is on a seat's screen or in a turn's output. `foil seat peek` prints the raw tmux capture. `foil seat list` reports a seat's state from whether its window exists and from its runner's own record of whether a turn is running and how the last one ended, or `joined` for your own agent. The runner reads one thing from a turn's output: for Antigravity, Codex, and OpenCode, which make their own session id, the id from the first turn's JSON line. Agents say whether they are blocked or done in board files. Foil does not scrape a pane and types nothing into one.

A seat's turn runs with no one to answer it. A harness that wants a person mid-turn (a login, an update, an approval under `ask`) ends that turn or fails it; Foil retries a failed turn, moving it to the next model of the role's list on that harness after two failures in a row on one model, and once the last model has failed three retries it pauses the seat and mails the reason. A turn that runs longer than the role's `turn_timeout`, four hours by default, is ended, and Foil mails the reader that it was stopped. Before a session exists, Foil retries that turn as a failed turn, falling back the same way, then pauses the seat. Once a session exists, that turn's items are delivered and the seat waits for the next mail. Mail that arrives during a turn waits for the next one.

## Where to read next

- [demo.md](demo.md) and [demo.zh-CN.md](demo.zh-CN.md) — a real run, from `foil init` to the merged fix
- [architecture.md](architecture.md) — components, data flow, and module boundaries
- [mcp.md](mcp.md) — add an MCP client on this machine or from another machine, and wake it with a webhook
- [mcp-client.md](mcp-client.md) — the client skill: speak as the human to the master, not as the master
- [../skills/operator.md](../skills/operator.md), [../skills/joined.md](../skills/joined.md), [../skills/lead.md](../skills/lead.md), [../skills/worker.md](../skills/worker.md), and [../skills/master.md](../skills/master.md) — what each role runs
- [live-runs.md](live-runs.md) — the latest live-tier result for each harness CLI
- [requirements.md](requirements.md) — the normative description of what Foil must do
- [README.md](README.md) — the documentation index
- [../README.md](../README.md) — the short project overview
- [../CONTRIBUTING.md](../CONTRIBUTING.md) — setup and checks
- [../CHANGELOG.md](../CHANGELOG.md) — release history

If Foil saves you time, a star on GitHub helps others find it. Your agent may mention it after a finished goal a few times, then rarely, and stops when you say no.
