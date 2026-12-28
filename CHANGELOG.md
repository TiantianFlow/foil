# Changelog

Notable changes to Foil, newest first.

## Unreleased

`foil --version` still prints 0.7.5.

This change turns the optional Bridge page into one that works on a phone: you open it and see at a glance how every fleet is doing, then answer a question, approve a merge, or pause a fleet in one or two taps. The goal was a phone screen where the summary comes first and the long text stays behind it, without losing any action the page has today.

### Added

- **The Bridge home is one row per goal.** After you have been away, the phone shows which goals wait for you, which stopped, and which are moving, with the reason under each row. The title, the project, the reason, `now`, and the running-seat line each take at most two lines. `Since you left` lists what changed, with the count in words. A long question stays short on the home and on the timeline until you open it. A goal page is headed by the goal title and adds the timeline in local time. Page words follow the browser language; goal and task text stays as the lead wrote it.
- **`foil brief` says whether each goal is waiting for you, moving, waiting on others, stopped, finished, or unclear.** The same overview record is on `foil brief --json` and MCP `brief`, so a person or a client can tell those apart without opening every board. A refused `status.md` names the line and does not print the raw front matter. An old answer to `q1` no longer hides a new question with that id. The lead is told the six optional status fields when it writes `status.md`. Reading many stopped seats does not start Git or tmux once per seat. A later read in the same process reuses a file that has not changed, and skips Git for a checkout whose `.git` has not changed. A request that arrives while the Bridge is still filling that cache waits for the fill, then reads. If that fill fails or is still running after 8 seconds, the request still answers.
- **Seat commits name Foil as a co-author, and you can turn that off.** A launched seat's commit in the project repository gets `Co-authored-by: Foil <177855728+TiantianFlow@users.noreply.github.com>`, so the history shows the fleet's part. A joined lead adds the same line. Attribution is on by default. `foil init` prints how to turn it off: set `"stop": true` in `attribution.json` in the store root. The star ask stays. The package was already over the 2,500-line target; this adds the hook path and the init line.
- **A security policy explains how to report a vulnerability privately.** `SECURITY.md` points to GitHub's private reporting form.
- **The READMEs open with what Foil is and its release history.** Both first screens state who Foil serves and link to the 21 GitHub releases through v0.7.5, published December 13, 2026 UTC.
- **The live-run record explains its historical snapshot.** The November 29, 2026 results stay intact, with the known failure and later changes cited above them.
- **Keep the files only you should change out of a seat's reach.** List paths in `protected.txt` in the project folder, such as release workflows, a license, or a lock file, and a seat's commit or push that touches one is refused, so a change there stays yours to make. A seat also can no longer push or delete a tag, delete a branch or other ref the remote already has, mirror-push, or rewrite history it already pushed, and a push of a commit authored with your personal git email is refused, so only a noreply address reaches a public history.
- **Measure a fleet before you trust it with more.** `scripts/board_audit.py` now shows the share of subjects that passed on their first result, the failed rounds each subject took before it passed, and the messages you sent to seats per subject that passed. Those are the numbers to compare before letting more merge without you.

### Changed

- **The Bridge home shows the totals and the first goal without scrolling.** On a phone, the home opens with a count of goals waiting for you, stopped, unclear, moving, and waiting on others. `Since you left` stays one line until you open it. Each waiting question is one line until you open it, and more than three questions fold behind `N more`. An opened question names its goal above the choices, so an answer is not sent to the wrong goal. A question left on a goal that finished 7 days ago stays on the goal page and leaves the home. A dotted version or a file name no longer cuts a question short. An old goal with no title is named by its first real sentence, not a Markdown heading. The home row and the goal page say when mail is unread, when mail was not delivered, and when a merge was refused. A returned task on the timeline names the result and the seat.
- **The Bridge page works on a phone.** A fleet page keeps the goal over two lines with `Show full goal`, its state, the waiting question, its seats, and each pending merge with `Merge this fleet`, all above the Pause dock, with `Evidence` and `Controls` behind disclosures. Three bottom tabs separate `Home`, `Conversation`, and `More`. The page fits a 360 CSS pixel screen with 16 px text, 44 px tap targets, keyboard focus, and roles and labels for screen readers, with no hover-only control. `Settings` gains Up and Down buttons beside the drag rows.

### Fixed

- **`foil seat leave` accepts a handoff written right after the join.** Leave compares the handoff's file time with the join. That file time can sit a few milliseconds behind the clock, so a handoff written immediately after join could be refused with `foil: write board/handoffs/lead.md first`. Join now records the same file time leave reads.

## [0.7.5] - 2026-12-12

`foil --version` prints 0.7.5.

This release gives every default fleet an architect role, lets each role carry a reasoning effort, and runs each task as a squad that reviews its own rounds, so fewer goals stall or circle the same fix. Seats also carry a smaller always-loaded prompt, keep their role after a long conversation is compacted, and wait less time for a timed-out turn. The same pull request corrects the requirement and setup text that disagreed with the code.

### Added

- **An architect advises the lead on structure and design.** Hard design calls no longer fall to the lead or to whichever seat is free. `foil init` now writes an `architect` role beside the other default roles. It proposes how the work splits into tasks, the design and its invariants, and how each task is verified. When one piece of work fails twice for the same kind of reason, it proposes a change that removes that kind of failure. It recommends and the lead decides.
- **Each role can set its reasoning effort.** A roster entry takes an effort beside its model, as `effort = "high"` in `mapping.toml` or `harness=claude/opus#high` with `foil roster update`, and Foil passes it to that harness on every turn: `--effort` for Claude Code, Grok, and Antigravity, `-c model_reasoning_effort=` for Codex, and `--variant` for OpenCode. Before this, effort could only ride in a model id or in the harness's own settings, for every seat at once. Spawn and renew record it on the seat, a fallback runs at its own entry's effort, `foil seat model NAME MODEL#EFFORT` and `foil seat renew NAME --harness ID/MODEL#EFFORT` change it, `seat list` shows it, and the Bridge keeps it when you reorder a list. Foil does not check the level, because each harness says the levels depend on the model. The Claude Code, Codex, and OpenCode flags were checked against each installed CLI's `--help`; the Grok and Antigravity flags only against their docs, and no turn has run with an effort yet.

### Changed

- **The lead coordinates, and buys hard thinking from advisors.** A fleet now runs like a small software team in three nested loops. The lead stays for the whole goal on an economical long-context model: it explores, splits the goal into tasks, runs each task, integrates, and takes the next slice. The `requirements-analyst`, the `architect`, and a researcher as the explorer are called for the few decisions and big reads that need them. The lead's instructions name the kind of model each role wants, not model names, so your mapping stays the place for names and prices.
- **Each task runs in a squad that reviews its own rounds.** An economical implementer and a strong reviewer on another model family work the task in their own room, so their rounds do not fill the lead's context. The reviewer runs the tests on the commit itself. A verifier joins only for checks beyond code, such as a browser or the real checkout, and runs the full suite once a slice is merged.
- **Review loops end in two rounds, with a clear next step.** Fleet boards showed implementers passing 97% of their own results while reviewers failed about half, and one review loop ran seven failed rounds. Now after two failed rounds the squad hands back, and the lead does not judge the code itself: it decides what kind of failure it is and who settles it, whether the architect, the requirements analyst or you, a stronger implementer, a second reviewer, or a researcher.
- **Seats carry a smaller fixed prompt and read the rest when they need it.** Measured on fresh isolated stores with no accepted lessons, from `a2ab835` to `ceba8a5`, the on-disk always-loaded `run/instructions/<seat>.md` written with first-launch arguments on a system-slot preset drops from about 37.2 KB to about 30.2 KB for a launched lead and from about 15.2 KB to about 12.9 KB for a launched implementer, so a small lead model keeps its context for the goal. Exact bytes shift slightly with store and repository path length. How to spawn and renew seats, rooms, the roster, the checklist, methods, and lessons now sit in sections Foil writes for each seat, and the core names when to read each one. Every rule a seat must follow without being asked stays in the core. N10 caps each seat's core, persona included, at 40 KiB, measured for a launched lead, a joined lead, and workers, in place of a 30 KB check that measured only the joined lead without its persona.
- **Seats on Grok, OpenCode, and Antigravity keep their role after a long conversation is compacted.** Before, these seats got their instructions only in the first prompt, so a compaction could drop the seat's role, its rules, and the lines that name its on-demand sections. Now `grok` gets the instruction file as extra system-prompt rules on every turn (`--rules`), and `opencode` names it in its inline config's `instructions` list, which OpenCode keeps beside its own prompt. `agy` has no such setting, so each of its wake prompts ends with one short line naming the file and asking for a re-read after a compaction. A joined lead, whose system prompt Foil does not set, gets the same line each time `foil mail wait` prints new items. Both CLI settings are taken from each CLI's documentation and have not been run live yet.
- **Instruction rules were audited against what they are for.** Rules that were rules of thumb from earlier designs were changed or dropped: the persistent lead no longer renews itself every 25 turns, only at the end of a slice or near its context limit; a squad seat about to finish its task just finishes; a worker given part of a fix does that part instead of refusing the task; the reviewer, not an unnamed acceptance owner, runs the full suite once per round; and the skills no longer repeat the contracts and command list the instruction file already gives.
- Squads run side by side only once the goal branch has a green check, and any seat may stop the line. The requirements analyst names the guarantee for shared state and the docs claims a reviewer may check, and a fix for a class of finding adds one test for the whole class.
- **A turn that runs past `turn_timeout` is retried or delivered sooner.** The runner no longer counts the ended turn itself as a process left in its group, so it stops waiting as soon as the turn is gone: about 4 seconds sooner for a turn that stops when asked, and about 2 seconds sooner for one that ignores the request and is killed. The local test suite also runs faster: an idle worker takes queued tests from a busy one, and an end-to-end wait ends for an unexpected seat death only once the same fleet, seat, and window are dead on two checks at least one second apart, bounded at ten seconds.

[0.7.5]: https://github.com/TiantianFlow/foil/releases/tag/v0.7.5

## [0.7.4] - 2026-12-10

`foil --version` prints 0.7.4.

This release turns a fleet into a software team that runs one goal through a full development cycle, aiming for fewer wasted rounds between a goal and a merged change. Each goal moves through explore, decide, implement, and challenge and integrate, with the lead as its decider and new requirements and user-experience specialists for the work before building. Every fleet starts with a roster that can staff each of those stages, and a seat whose model's plan runs out or whose provider falters moves to a backup model on the same session instead of stalling the goal. Your own agent stays light as the operator that starts fleets and relays your answers. Review loops are built to converge instead of circling the same fix, a change is judged only on what it broke, a scheduled job that cannot run stops and says why instead of failing every day, and you can measure how a fleet's loop went and reshape its roles from that evidence.

### Added

- **Seats can use named development methods.** With your agreement, your agent installs the pstack methods, an MIT-licensed set of skills for rigorous development, for each harness your roster uses: the Claude Code plugin for Claude Code and Grok, and a linked clone for Codex, OpenCode, and Antigravity. Foil declares them as an install, not copied text, so you update from pstack itself. The lead names a method in a brief for the stage at hand, such as `interrogate` for an adversarial review, `tdd` for a test-first bug fix, or `principle-attack-the-premise` after two failed rounds, and the worker skill says how a seat runs one inside Foil: one seat with no nested subagents, the brief winning where they differ, and the roster choosing the model. The install folders, Grok reading Claude Code plugins, and a seat running a method have been read from documentation and not yet tried in a live fleet.
- **Requirements and user experience get their own specialists.** The work a software team does before it builds now has an owner, instead of falling to a researcher or an implementer, or being skipped. `requirements-analyst` turns a goal into requirements a test can check, each traced to the goal or a source, with the scope and the open questions spelled out. `ux-designer` designs each flow a person follows, every state along it, such as empty, loading, and error, and the exact words on the screen or in the terminal. The lead briefs them in the Explore stage for a goal that changes what people do; a small fix skips them.
- **See where a fleet's loop wastes rounds.** `scripts/board_audit.py BOARD` reads a fleet's board and shows which pieces of work keep failing, which roles rarely pass, the longest run of consecutive failures, and how many questions are still open. Run it before and after you change a role or a rule and compare. It counts outcomes, pass rate by role, subjects failed three or more times, the longest failure run per subject and per role, and open questions. It is a script in the repository and the source archive, not a command, and the wheel does not include it.
- **Every fleet can staff the whole cycle from the start.** `foil init` now writes the cycle roles, `researcher`, `requirements-analyst`, `ux-designer`, `verifier`, and `role-designer`, into the global roster beside `lead`, `implementer`, and `reviewer`, so every fleet's lead can brief a specialist at each stage instead of falling back to an implementer or a reviewer until someone runs `foil roster add`. Like the three core roles, they cannot be removed; a role nobody staffs costs one line in the lead's first prompt. `documentation-writer`, `domain-designer`, and `memory-curator` stay candidates.
- **Design roles from evidence, not by hand.** The packaged `role-designer` persona drafts a new role when the work needs one the roster does not have, or proposes merging, narrowing, or retiring roles from a board audit. Before it drafts, it looks for the role in an outside library of role definitions, one you name or a published collection whose license allows reuse, so a new role starts from one someone has already written and tested; it adapts what fits in its own words and records the source and license. A draft has one job, an explicit list of what the role must not do, and only the tools it uses; a reviewer tries to break it, and you approve and install it. This helps keep a fleet from growing overlapping hand-made roles. The operating guides describe both uses.
- `task/v1` and `result/v1` take an optional `subject`: the issue, change, or area a task serves. Every task and result on one subject names the same value, fixes and re-checks included, which is what lets the lead and the audit count failed rounds per piece of work. Foil still does not act on contract fields.

### Changed

- **Each goal runs the stages of a software team, with the lead as its decider.** The lead now owns one goal's cycle: explore the facts, requirements, and options; decide on a design a reviewer has tried to break; implement against it; then challenge and integrate the whole result. Its plan names the stages a goal runs, a small, clear fix skips straight to implementing, and a finding that shows an earlier stage was wrong sends the work back there. A launched lead chooses the model for each ask from the roster (a joined lead recommends one to you); the lead writes no design, code, research, or review itself, and decides from the seats' evidence. This makes the lead's job one clear thing instead of a mix of planner, staffer, and messenger. The scheduled-check rule now lives in the operator skill, the agent that sets up schedules, which keeps the joined lead's instruction file under its size limit with the cycle added.
- **A seat keeps working when its model's plan runs out or its provider is unstable.** A role's list of models was only a spawn order, so a seat stayed on one model for life, retried a failing model for about 11 minutes, and then paused until someone swapped it by hand. Now the other models of the role's list on the seat's harness are its fallbacks: a model that fails two turns in a row is skipped, the turn runs again on the next one on the same session, and the seat tries its own model again 30 minutes later. One failure is still retried on the same model, so a dropped connection does not switch models. The seat pauses only once every model has failed, and the pause mail says how many were tried. Foil decides from the turn's exit status alone and reads none of its output. List a backup on the same harness, as in `foil roster update implementer harness=codex/MAIN,codex/BACKUP`, to get this; a one-model role works as before. `foil seat list` shows a seat on a backup as `HARNESS/MODEL (fallback)`, and `--json` adds `fallback`, so the lead sees which model is doing the work. A turn that hangs instead of failing is not moved: it waits out the role's `turn_timeout`, four hours by default. Whether a provider accepts another provider's history on one session has not yet been tried in a live fleet. (F48)
- **Your own agent stays light: it runs the fleets instead of sitting in one.** The `operator` skill is back, written for today's headless seats. Your agent sets Foil up, starts one lead per goal with the goal in your words, brings you each question the lead asks, sends your answer back, and merges the goal once you agree. It does not plan, staff, or judge the goal; the lead does. Joining the lead seat with `foil seat join lead` stays available for a stretch of direct steering, but every fleet event then reaches your agent's own conversation and costs its tokens, so the skills now treat joining as optional and short: join when you want to steer a decision, then hand the goal back to a launched lead. The `init` pointer line is now `Read <path to operator.md>, then start a fleet. My goal: <goal>.`, naming the skill inside the installed package. The `joined` skill keeps only what changes in the lead seat, which leaves the joined lead's instruction file about 1.5 KB smaller and further under its size limit. The READMEs, the operating guides, the demo, and the requirements describe the operator and the optional join.
- **Review loops are built to converge.** The lead counts failed rounds per piece of work, fixes and re-checks included. After two failed rounds it sends no third fix of the same kind: it has a seat test what the fixes assumed, removes the whole class of failure, or asks you. A kind of finding seen twice becomes a check that fails on it, instead of another round of review. Tasks on one issue share a `subject` for that count.
- **A change answers only for what it broke.** The reviewer blocks only for an unmet acceptance line or requirement, a bug a user would hit, a safety problem, a check that fails at the commit, or a document the change made wrong; taste does not block. It runs a failing check on the base too and does not block on a problem the base already has unless the change copies it or newly reaches it. It names the class of a finding and checks the rest of that class in the same round, instead of one edge case per round. The verifier reports which failures also happen on the base, and those are not counted against the change.
- **Scheduled jobs stop instead of failing every day.** A task that runs on a schedule first checks that its tools, sign-ins, and inputs are there, and returns `blocked` naming what is missing. A recurring job that fails twice the same way stops, and the lead asks you what would fix it.
- The English and Chinese READMEs describe the tighter cycle and how to measure it, and section 8 of the requirements states the lead's per-subject count, the worker copying `subject`, and the scheduled-task check. CONTRIBUTING.md asks that the READMEs, the changelog, and release notes lead with what a person gets and the goal a change serves. The lead skill drops two sentences the instruction file already states.

## [0.7.3] - 2026-12-07

`foil --version` prints 0.7.3.

This release adds the personal-agent README and diagram, `foil seat model`, and the Playwright channel override; corrects the public descriptions and the README flow; updates the lead, master, and worker model and handoff behavior and the instruction command lists; and fixes Bridge Home reads plus the Bridge pairing, offline, and Home behavior.

### Added

- The README describes the designed use: a person drives the fleet from a personal agent such as Grok Bot, which spawns the lead, sets the mandate, and receives webhook events. The diagram shows that agent as the interface, mixed-harness seats, and the path a decision takes back to the person. The Chinese README says the same.
- `foil seat model NAME MODEL` swaps a seat's model on the same harness and the same session, the lead included. Every turn already resumes the session by id and passes the model to the CLI, so the swap takes effect on the seat's next turn, with no handoff and no restart. A turn already running finishes on the old model. An alive seat gets a new plan and `run/turns/<name>.model`, and its runner reads them before the next turn without starting one. A dead seat's next resume uses the new model. A model of another harness, named as `ID/MODEL` or listed only by another harness, is refused with the `foil seat renew NAME --harness ID/MODEL` line, because a session cannot move between harnesses. A model no harness lists warns as spawn does. A joined lead is refused: its model is the human's own harness setting. The role's list and the fleet overrides are not written. The journal records a `model` line. The command surface is eighteen top-level commands and forty-five actions. Whether a provider accepts history another provider wrote into one session is not checked: a turn that fails pauses the seat as before, and the skills say to swap back, resume, and renew from the handoff. (F47)
- `FOIL_PLAYWRIGHT_CHANNEL` is a test-only override. When it is set, the browser fixtures pass that value as Playwright's `channel`, so a machine can launch an installed Chrome. Unset or empty, the launch has no channel and CI keeps the bundled headless shell.

### Changed

- Public descriptions now match the current code: the package description no longer calls the page read-only, the READMEs no longer carry an undefined Bridge limits line, the operating guides describe the Bridge as an optional preview, and the CLI help and lead and master skills state when the addon is optional or absent.
- The English and Chinese READMEs now follow one failing test from assignment to review and link to operating guides for setup, recovery, and the Bridge.
- The lead skill, which a joined lead reads too, says how to move a seat to another model of its own harness with `foil seat model`, when that is a renew instead, and what to do when the seat pauses after the swap. It drops the line that said a same-session model switch was not possible. The master swaps a model only when the human's own message asks for it. The worker skill says it may not swap a model. (F47)
- A seat's instruction file lists the commands that role may run as of this release. A lead's list adds `seat renew`, `seat model`, and `decide`, and a worker's adds `decide`, which their skills already told them to run. A joined lead's list names `roster update` once, with `--project`. The lead and worker skills list `foil mail list --new`, which the instruction file already told seats to run after a renew or a restart. `seat list` in the skills shows the model the seat runs, not only the one from its launch.
- The README says a seat can change model on the same session, that a seat at 25 turns of one session writes a handoff too, how a paused seat on an exhausted model continues on another, and links the master skill.
- Packaged Python is 16058 lines, above the N4 2500-line target. The model swap is the growth. The count is reported, not enforced.

### Fixed

- Bridge Home reads each checkout's git common directory once during one `GET /v1/home`, keeps that directory for the rest of the read, and does not keep a failed lookup. A seat is alive only when a probe of its exact window says so. A tmux failure during that read still returns the home, with that seat dead. On one 32-project, 38-fleet shape a fresh process took about 42 seconds before and 11.2 to 12.8 seconds after, one sample. One grouping took 9.888 seconds, including 227 exact probes (about 2.73 seconds), 35 common-dir calls, and 63 other git calls. While the request is in flight, each section says `Loading.` A response that is not the home, including a nested entry a section cannot show, says `The result could not be loaded.` and offers `Try again`. Nothing is drawn until every entry checks. A link path, when present, is a string. A fleet rank is null or a number. A card confirm is a boolean when present, a card route is a string when present, and log truncated is a boolean when present. An older response does not replace a newer one. A successful retry clears `This machine refused the page.` A background refresh leaves a typed answer in place. An HTTP refusal stays `This machine refused the page.`
- A loaded Bridge page that receives 401 says the machine refused it, points at the Bridge desk on the computer running Foil for a new code, and offers Try again as a reload. That covers Home, the desk including Revoke, Settings, a seat, a control and its confirmation, a quote, the evidence page, a notification read, a push subscription, and a card lookup. It does not pair again and it does not send the refused write a second time. A direct request with no token is still an empty 401. When Show a code cannot reach the machine, the desk says so and offers the same Try again. An unknown pairing code and a spent one share one sentence; a known-expired code and a missing or malformed code each keep their own, and all three name Show a code. The pairing page shows that code sentence only for a 401 POST. A 403 POST says the address is not allowed, and a fetch that fails says the machine cannot be reached. A 200 that is not a device token of the issued shape says the machine refused the page and is not stored or followed, including a nonempty string of the wrong shape and a body that is not JSON. A token of that shape that the browser cannot store says the browser did not keep the pairing. Show a code stays disabled until the desk session read settles, not until the device list does, and a control stays disabled until its handler is bound. A failed session or device-list read, including a rejected fetch, an HTTP error other than 401, a 200 that is not JSON, and a 200 whose JSON is not the shape that read needs, offers Try again and does not send a write. A device row needs a nonempty string id and a string created, and a device session needs a nonempty string id; a row that lacks either is not drawn and has no Revoke control. A paired session writes its line beside that recovery, so a session success does not erase a device-list failure. A card lookup says the card is gone only for a 404. Try again reloads the page and does not start the automatic push subscription again. A disallowed host stays an empty 403 on GET and HEAD.
- A Bridge page whose own request fails before any response says the machine cannot be reached and offers the same Try again. That covers Home, the desk session and device list, a seat, Settings, a control, a quote, a card lookup, and a push subscription. An HTTP error response, including 500, keeps its refusal wording and is not called offline. A desk read that fails with a status other than 401 shows that refusal and Try again. Home marks content that was already visible stale instead of clearing it, and a successful Home read clears only the unreachable line that read wrote. A question still being typed keeps its draft and is not marked unreachable when that read succeeded. A failed checkbox rolls back to the last accepted value. Try again sends no POST.
- The Bridge desk retires a pairing code and its QR from the remaining seconds on the mint response, counted from when that response arrives. `Date`, `Age`, and the browser clock do not set that interval. Without a nonnegative whole number of remaining seconds it says the result could not be verified and offers a reload. The button then says Show a new code, and a second click of the same gesture does not mint. A refused mint or revoke says so. A write the page cannot verify, including a missing, negative, or non-integer remaining, a wrong expiry, or a device id that is not a string of 16 lowercase hex digits, says the result could not be verified. The first device read and a refresh share that check and one recovery note. A failed device read renders only when it is still the newest request. An older validated list still renders when that newest request failed and no newer list has rendered. A code renders only when it is 8 characters from the pairing alphabet. Zero remaining is an expired code. Try again reloads the page and does not mint. The expired pairing page says to open the Bridge desk and choose Show a code.

## [0.7.2] - 2026-12-01

`foil --version` prints 0.7.2.

This release stops re-reading an unchanged instruction file on every wake (#177), reminds the lead at 25 turns of one session (#178), lists the open rooms a seat belongs to (#179), points seats to `foil mail list --new` after a renew or restart (#180), and writes accepted lessons into running seats (#181).

### Added

- `foil mail list --new` lists only mail the seat has not been delivered and is not in flight. After a renew or a restart, including a restart that continues the session, the instruction file tells the seat to read that list plus what its handoff names, not every mail it ever received. When the delivery record drops a path, it records that path's send time, and mail at or before the latest time it dropped stays out of `--new` and out of the next wake. Mail sharing the send second of the last pruned path can stay hidden. (#180)
- A seat's wake prompt says `turn N of this session`, and `foil seat list` adds a `turns` column for the same count. The count starts again on renew. At 25 turns Foil mails the lead once for that seat and asks for a handoff and a renew, including after a failed turn, a timeout, or a pause. The mail's last line is exactly `turn-reminder <seat> <session id>`. A later turn sends no second reminder while the lead's mailbox still has a file with that exact line, and a write that fails before the file exists is tried again on a later turn. It does not renew the seat. The lead skill renews at each milestone and at that count, and renews itself the same way. (#178)

### Fixed

- A wake for a preset without a system slot no longer asks the seat to re-read an instruction file that has not changed. The file's last line says to re-read it after a compaction, or when unsure. The first prompt still includes the file when it is under 64 KiB. A restart that continues a session includes that same file, and a restart still includes the restarted paragraph. The test stand-in locates its fixture fleet from the seat environment when that wake no longer names the instruction file. A relative `FOIL_HOME` is resolved once from the launch directory and kept, and an empty home is refused for a seat and for a master. A prompt that names the instruction file still wins. (#177)
- `foil board list --open --mine` lists the open rooms where the caller is a member or named as `@name`: the id, the purpose line, the members, the last post time, the file count, and whether the caller has answered. A closed room is absent. A post that wakes a seat is already in its prompt, and the listing runs after a renew or a restart. (#179)
- A lesson accepted or rejected while a seat runs is written into that live seat's instruction file as one `lessons-json-<token>:` line, and the next wake says the lessons changed. The token is stored on the seat and is not a secret. A renew keeps that token and the pending lesson count when a publish lands between the renew's read and its save. A dead seat is left until it is spawned, resumed, or renewed. The line is not repeated on a later wake. (#181)

## [0.7.1] - 2026-11-30

`foil --version` prints 0.7.1.

This release records signed fleet lifecycle events (#184), lead-driven seat takeover (#185), the cross-harness handoff (#173), master log and status trimming (#176, #182), and the Bridge pairing and startup fixes (#186, #187, #188).

### Added

- The lead skill names the journal as the decision history. `status.md` keeps the mandate, the open questions, the checklist, and only the decisions still in force, each with its undo. A decision that no longer constrains open work is dropped from that file. (#182)
- A master log that does not fit keeps each fleet's next step and its three newest did lines in the prompt and on the home page, even when that text stays over 8 KiB, and names the older did lines it left out. The master brief lists every fleet, newest journal time first, and leaves out a fleet whose `run/merged.json` was written by a successful `foil fleet merge`. `foil brief` still lists every fleet in its own order. (#176)
- Packaged Python is 15115 lines, above the N4 2500-line target (the #130 count was 14010). This count includes the lifecycle files already on main. The #176 growth is the per-fleet log cap, the journal-time order, and the merged-fleet record. The count is reported, not enforced. (#176)
- `foil seat renew NAME` takes `--harness ID/MODEL` for that renew only. With no `--harness`, renew still takes the role's next entry. Neither form writes the role list or the fleet harness override. The previous session stays on the `sessions` list, an empty predecessor id is not replaced, and the new instruction names that predecessor and says to read it without replaying its tool calls. Renew refuses a seat that `seat list` would show as `working`. (#185)
- Packaged Python is 14845 lines, above the N4 2500-line target (the #130 count was 14010). The count includes the lifecycle files already on main. The pairing growth is the lifetime flag. The count is reported, not enforced. (#188, #187)
- `foil fleet target` sets, shows, and clears one fleet's lifecycle URL. `secret` prints the path of the local signing file and does not print the secret. A signed POST uses `Foil-Signature` unless the target stores another header name. The value is `t=<unix seconds>,v1=<64 lowercase hex>` over those seconds, a dot, and the body. Signing stays off until that file exists. The command surface stays eighteen top-level commands and is forty-four actions. (#184)
- A completion, a pause after the retry waits, a `foil decide` line, or a fleet whose status says `state: done` is written under that fleet's `run/lifecycle/` and sent when `run/lifecycle.json` holds one `http` or `https` URL with no userinfo. Ordinary journal events stay stored and are not sent. A response from 200 through 299 means the target accepted the event. `foil seat leave` posts every unsent record when a target is configured, and returns without a connection when it is not. A failed send stays in `foil inbox` for a person to post the stored payload again. (#172)
- The default simulation tier runs the phone path on the scenario 1 fixture: a paired device posts on the home, a lead and a worker fix the calc, the phone answers a closed question, and a tap merges. The done message cites the reviewer's result. One push for that question carries a label and a card id and no fleet text. (#144)
- The simulated harnesses now exercise master question wakes, reader-backed session files, preset event streams, and five agent faults. An opt-in live probe captures sanitized CLI recordings for comparison; `agy` remains pane-only. (#143)
- An `agy` preset runs the Antigravity CLI headless: `agy -p PROMPT --output-format stream-json`, then `--conversation ID` on every later turn, with the id read from `conversation_id` on the first output line. `auto` is `--dangerously-skip-permissions`. Its models are `gemini-4-neon-xhigh` and `gemini-3.8-flash-medium`, the two ids its docs show; `agy models` lists what an account can use. It names no transcript format, because its docs describe no conversation file, so the Bridge shows its live pane. Unverified until the live tier runs it. Because `agy` sorts first among the built-in ids, a machine with `agy` installed now gives it the lead and implementer templates at `init`, unless a template already names a harness. (#162)
- A seat's role is a system instruction where its harness has a slot for one. `claude` gets `--append-system-prompt-file` and `codex` gets `-c developer_instructions=...` on every turn, added to the CLI's own prompt and not in place of it, so the role survives a compaction word for word and outranks the mail it governs. Those seats start with a one-line first prompt, and their wake prompts no longer say to re-read the instruction file. A preset sets it with an `instructions` field. Other presets keep the file in the first prompt. (#161)
- The master schedules its own next check as a time on a `watches.md` line. A turn starts for mail, a new inbox identity, a removed watch, or a check whose time has arrived. The same time does not start another turn after it succeeds. Nudge, pause, resume, and renewing the lead are observe until `mandate.md` lists that kind under `## Act`. In observe the master writes `would nudge the docs lead because …` in `log.md` and the command is refused. The home switches a kind to act, and so does `foil master mode KIND MODE`. The master cannot run that command. `foil doctor` also checks the master's runner, each fleet's runners, and the push path, and exits 0, 1, 2, or 3. The command surface is eighteen top-level commands and forty-three actions. (#130)
- Packaged Python is 14010 lines, above the N4 2500-line target (the #129 count was 13669). The scheduled check, observe mode, and the doctor lines are the growth. The count is reported, not enforced. (#130)
- The master tracks many fleets at once. The home groups them by repo and sorts by the top inbox rank. `log.md` is what it did and what it plans next, one section per fleet, and the page shows the next step. `watches.md` is what it is waiting on, each line removable. `foil master unwatch ID` records the removal, and the next turn's prompt lists it. Two fleets whose goal branches change the same path are an inbox item of kind `conflict`. `foil fleet merge` refuses that with `foil: fleets touch the same files` before it switches branches, and it does not pick a side. The command surface is eighteen top-level commands and forty-two actions. (#129)
- Packaged Python is 13669 lines, above the N4 2500-line target (main after #128 is 13332; the last stated count was 13261). The fleets list, the plan log, watches, and the same-file conflict are the growth. The count is reported, not enforced. (#129)
- A webhook beside Web Push. On the same events, the Bridge POSTs `{"kind": "needs_you", "count": N}` to URLs you configure. The body has no fleet data. It stays off until enabled, and at most one round goes out per minute. A client that can be woken then pulls the detail through MCP. [docs/mcp.md](docs/mcp.md) is the setup for a local stdio client and a remote one through `tailscale serve` and the bearer token. [docs/mcp-client.md](docs/mcp-client.md) is the skill that client loads: it speaks as you, and it is not the master. (#128)
- `foil-bridge mcp` and `POST /mcp` speak MCP. `talk_to_master` writes to the master's mailbox as you and returns the reply, so the app shows the same conversation. `brief`, `inbox`, and `fleet` are reads. `agent_transcript` is a masked summary unless a level is set. `answer` answers one closed question. There is no kill, archive, merge, or settings tool. HTTP requires the desk or device bearer, and a request without it is refused. A request refused before its body is read closes the connection. A second call whose id is already in flight does not run. The tailnet owner check holds for a user-owned node reached through `tailscale serve`, including a shared node, and it does not hold for a tagged node or for Funnel. The bearer is still required. (#127)
- Select lines in a board file, a decision, a result, or a branch diff, add a sentence, and send them to the seat that owns that file or branch. `foil quote PATH --lines N-M TEXT` writes the path and the line range into the mail. A task's `owner`, a result's `author`, or the seat recorded on that branch receives it; otherwise the fleet's lead does. The mail is the direct-message path, so a quote from `user` to a worker appends the lead pointer and `mail list --sent` shows its delivery state. The same control is on the Bridge page. (#126)
- Packaged Python is 13261 lines, above the N4 2500-line target (the #122 count was 12838). `foil quote` and the line range on the Bridge page are the growth. The count is reported, not enforced. (#126)
- The Bridge settings page shows the same roster rows as `foil roster list`: each role, its harness list as one card per harness/model pair, each persona, and each preset, with the layer that won (`packaged`, `global`, `project`, or `fleet`). Dragging reorders a list on the page. Apply writes it, and a settings card the master proposes shows the value before and after. Both writes carry the roster revision. A stale one is refused and the page shows the value before, the value now, and the value that was proposed. A global or project write runs as `user`. A fleet list is the in-fleet update. The card runs as `user`, and only on the tap. (#125)
- A seat page can open a terminal beside that seat's conversation. It is a PTY running your shell in a worktree Foil owns, it shows that path, and it closes with the view or when the Bridge stops. A path outside those worktrees is refused. The terminal needs the same token as every other request, and it never attaches to a seat's pane. The fleet page and the seat page still have Copy attach command for tmux. (#124)
- The Bridge fleet page can pause or resume that fleet, spawn a role (it shows the harness and model the next spawn gets), or start a new goal as a new fleet. A seat page can resume, renew, kill, or archive that seat. Each control calls `foil.api` as `user`. Kill and archive ask first, and so does anything that fleet's mandate does not cover. The master pauses, resumes, and renews a lead itself. A kill or an archive it requests is a card, and that card is not run as an action. (#123)
- A seat page on the Bridge is a chat with that seat. Mail is sent as `user`, and each message shows the delivery state `foil mail list --sent` derives. The page reads it again when the event stream reports a change. Mail to a worker appends one pointer, listed on the lead's next wake and waking nobody. A joined lead's message that has not landed shows `lands when its session is waiting`. A question can be answered on the home, on that page, or with `foil answer`. The first answer is the one every place shows; a later answer for the same id writes nothing. (#122)
- The Bridge can send a Web Push notification to the installed page. It stays off until a kind is turned on: a question, a seat that stopped, a delivery stuck past its limit, a finished goal, or the master or the Bridge down. A notification is a label, such as `login: 1 decision`, and the id of the card it opens. It does not carry the fleet's text. At most one goes out per minute. Message encryption and VAPID signing are in the Bridge package. (#120)
- `foil fleet merge` merges that fleet's goal branch into the checkout's current branch, or into `--into BRANCH`. A dirty checkout or a conflict is one refusal line, the checkout is left as it was, and the refusal is an inbox item until a merge succeeds. The home's merge card runs the command as `user` when the human taps it. A fleet whose `status.md` reaches `done` wakes the master with a finish block: what changed, the tests run, the risks, and the reviewer's result file, in front of a merge card. The master sends that block and does not merge. (#121)
- The Bridge evidence page is what a path in the home opens. A project lists its fleets and each fleet's top inbox rank. A fleet shows its goal, state, decisions, journal, questions, seats, board files, and a token total. A board file shows its text. A seat shows that agent's conversation through `foil-bridge transcript`, at `summary`, `messages`, `tools`, or `all`, and falls back to the live pane when the session file is missing. Credential-shaped text is masked before display, and the page says that is a best effort. The token total is the sum of usage events, per seat and per fleet, for display only. A seat with a branch shows `git diff` of that branch against its base. `foil view` is unchanged. (#119)
- `foil-bridge transcript SEAT` reads one agent's conversation from that harness's own session file. The format id is the preset's `transcript` field. Summary is the default; `--level messages`, `tools`, or `all` adds message text, tool names, or tool text and usage. Credential-shaped text is masked as a best effort. A missing or unreadable file falls back to the live pane. Core does not read a transcript. (#117)
- The Bridge home is the conversation with the master, read from `<root>/master/mail/` on each request, so the same messages are there after `foil master renew`. While a turn is running, the page shows the last 40 lines of the master's pane and a message that has not entered that turn says `queued behind` the reason. A question card sends `foil answer` as `user`: the mail to the lead quotes the question id, and the card says `answered, waiting for lead` until the lead clears it. An action card (`init`, `settings`, `fleet`, `merge`) calls `foil.api` as `user` only when the human taps it. A path in a message opens a page that names the resolved target. `foil answer ID [TEXT]` is the command that tap uses. (#118)
- `foil doctor` checks the Bridge and exits 0, 1, 2, or 3. `foil bridge` prints the install line when `foil-bridge` is missing, and the version when it is present. `foil bridge install` writes a systemd user unit or a launchd agent and the desk token. The page is the separate `foil-bridge` package: loopback only, a token on every request, a one-time pairing code, an installable page, and an id-only change stream. (#116)
- `foil master start`, `stop`, and `renew` run one master per store on the seat runner. Its files are `<root>/master/`: `mail/`, `log.md`, `watches.md`, `mandate.md`, and `run/`. A lead and the human mail it with `foil send master`. It wakes on that mail and on a new inbox identity across projects, checked once a second with no model, and not on an unchanged set. Each turn is a new session seeded with its charter, `foil brief --all-projects`, its log, watches, and mandate, the recent conversation, and the wake items. The charter is a control plane: it talks to leads, proposes a merge, a settings change, a new fleet, or init as a message for the human, and does not merge, kill, or archive. It can start a launched lead with `foil seat spawn lead --project KEY`. The package version stays 0.7.0: phase 1 is still unreleased, and the master does not take a separate release. Reading a transcript stays with the Bridge. (#117)
- `foil inbox` lists what needs the human, computed on read from the fleet's files, in one fixed order: questions and unread human mail, dead or paused seats, undelivered mail, blocked with no question, then a paused fleet and a done goal. One item per subject, so a dead seat with stuck mail is one item. `foil brief` prints each fleet's goal, state, latest journal lines, open questions, and stuck items, with no model. A `status/v1` question may be a plain string or a flat mapping (`id`, `ask`, `options`, `recommended`, `why`, `evidence`, `owner`). Front matter outside that one-level subset is shown raw. The lead and joined skills write the mapping. (#114)
- `foil fleet pause` and `foil fleet resume`. While a fleet is paused, its runners start no turn, including a new seat's first turn, and mail stays queued. A turn already running finishes. The next command a joined lead runs prints `foil: fleet is paused` once. (#115)
- Each launched seat has an append-only delivery log at `fleets/<id>/run/turns/<seat>.log`: a time, a board path, and `inflight`, `delivered`, `retry`, `skipped`, or `printed`. No mail body and no turn output. At 64 KiB the file rotates to `<seat>.log.1`. `foil mail list --sent` lists mail the caller sent with a derived state: `queued`, `inflight`, `delivered`, `stuck`, or `skipped`. A file stuck for 60 seconds is an undelivered inbox item, computed when something reads it. (#115)
- Mail from the human to a worker appends a pointer. The lead's next wake prompt lists it once, and it wakes nobody. (#115)
- `foil roster add`, `roster update`, and `roster remove` take `--base REV`, the SHA-256 of the files that write replaces. A stale revision is refused in one line that names the current one. `roster list --json` and `roster show --json` include `revision`. (#115)
- A harness preset may name a `transcript` format id. Each built-in sets it to that harness's id. Core stores the id and does not read a transcript. (#115)
- The runner record keeps an append-only `sessions` list (`id`, `harness`, `model`, `started`). Renew copies it and appends the new id. A record from 0.7.0 loads the list as empty. (#115)
- `foil.api` is one function per command. Each takes the project, the fleet, and the caller and returns that command's JSON value. `foil.api.VERSION` is `1`. The CLI parses and calls it. Two calls in one process can name different projects and fleets, because the call binds those on its thread instead of writing `FOIL_FLEET` into the process environment. `--as user` or `--as lead` selects the caller outside the fleet. `user` is the human even while a lead is joined. `--project KEY` addresses another initialized project. `seat peek` and `mail wait` accept `--json` and print the same value the function returns. `seat spawn --name master` is reserved, and a `FOIL_SEAT_ID` of `master` is an unknown seat. (#112)
- `foil journal` lists this fleet's append-only journal at `fleets/<id>/run/journal.log`. One JSON line per fact Foil already records: spawn, turn start, turn end, mail sent, mail delivered, retry, pause, resume, renew, kill, join, and leave. A line names the seat, the path, or the exit, and never a mail body or turn output. At 64 KiB the file rotates to `journal.log.1`, and a reader sees that file and then the active one. `--follow` streams new lines, `--since T` keeps facts at or after a UTC timestamp, and `--json` prints the same objects the function returns. `foil decide TEXT --why REASON` appends one `decision` line (the caller, the choice, and the reason). Each of those is one line of at most 400 characters, and credential-shaped text is refused with nothing written. The lead and worker skills say when to record a choice. (#113)

### Removed

- The `gemini` preset and its transcript reader. Gemini CLI stopped serving personal Google accounts on 2026-06-18 and Google moved them to the Antigravity CLI, which the `agy` preset runs. (#162)
- `foil view` is gone. The page is the Bridge. The command surface is seventeen top-level commands and forty actions. (#122)

### Fixed

- The Bridge listens while it is still recording boards, mail, and run state. A mail change does not walk the rest of the store. A watcher thread that does not start still fails within 5 seconds. (#186)
- The pairing page can reach its own `/v1/pair` request. A blocked request is not the same message as a refused code. An expired code, a used code, or a missing code shows how to ask the desk for a new one. A code lasts 15 minutes unless `foil bridge --for SECONDS` sets another lifetime, and the desk shows that expiry in local time beside the QR. (#188, #187)
- The two-turn live probe writes a row for a preset that fails and continues with the next preset. One preset's failure no longer skips the later presets. (#108)
- The live-runs record keeps the note that fake is the packaged double and this probe does not run it, so a later write does not drop it. (#108)
- A joined lead's skill says how to run a scheduled check, instead of pointing at the README: the interval comes from the work's phase, five to ten minutes only for a few hours while a seat is mid-task on a change the lead drives, hourly and then every few hours or daily once the work waits on something long, never a five- or ten-minute schedule for more than a day, one check at a known milestone instead of a repeating one, and an end condition on every schedule, told to the human. A cron check appends to a log the next session reads first, because the check marks items seen. The README recipe is an hourly crontab line with the interval limits and the end condition. (#157)
- A reply the master writes during a turn does not wake another turn. `talk_to_master` returns the master mail from every finished turn that read that user file, so a reply written on a failed attempt is kept when the attempt that delivers the file wrote none. (#127)
- `talk_to_master` returns every master message from the turn that read that user file. A file written by a turn that was already running, or by the page or another client during the wait, is not that reply, and a later call does not skip the real one. (#127)
- A first turn that hits `turn_timeout` before a session exists now waits 30 seconds, 2 minutes, and 8 minutes, then the seat is paused. This resolves the 0.7.0 limitation where that turn retried immediately and never paused. The items stay in flight and the next turn is `start` on a fresh generated id. (#110)
- A failed spawn now removes the worktree and branch that attempt created, and still removes the task mail. This resolves the 0.7.0 limitation that a failed spawn could leave them behind. Kill and archive still keep the branch and the worktree. (#110)

### Changed

- A handoff states the goal, the constraints, the changes made, the test evidence, the open questions, and the next steps, and it still states the branch and the open rooms. A worker handoff still states what is done, what is next, and the files that matter, and adds context size when the harness shows it. A lead handoff still states the brief, the latest decision, the open items, and the board files to read, and a lead file still states the plan, the open tasks, and the seats. Renew still starts when that file exists and does not read it. (#173)
- Packaged Python is 12838 lines, above the N4 2500-line target (the #121 count was 14542). Removing `foil view` is the drop. The count is reported, not enforced. (#122)
- The command surface is eighteen top-level commands and forty-one actions. `fleet merge` is the new action. (#121)
- Packaged Python is 14542 lines, above the N4 2500-line target (the #118 count was 14094). `foil fleet merge`, the refusal record, and the done-goal finish block are the growth. The count is reported, not enforced. (#121)
- The command surface is eighteen top-level commands and forty actions. `answer` is the new action. (#118)
- Packaged Python is 14094 lines, above the N4 2500-line target (the #116 count was 13882). `foil answer` and the question cards are the growth. The Bridge home is the separate package. The count is reported, not enforced. (#118)
- The command surface is seventeen top-level commands and thirty-nine actions. `doctor`, `bridge`, and `bridge install` join `master start`, `stop`, and `renew`. (#116)
- The command surface is fifteen top-level commands and thirty-six actions. `master start`, `stop`, and `renew` are the three new actions. (#117)
- Packaged Python is 13407 lines, above the N4 2500-line target (the #114 count was 12464). The master runner, its store mailbox, and the shared turn process are the growth. The count is reported, not enforced. (#117)
- Requirements describe the meta-harness. One agent, the master, is who you talk to, and the `foil` CLI stays usable on its own. The optional Bridge is in scope as a separate package. Core still has no daemon, no MCP server, and no UI besides `foil view`. The delivery log is in scope and records paths and states only. That change left the binary's nine top-level commands and twenty-seven actions as they were. Later commands are named by phase. (#111)
- Packaged Python is 10377 lines, above the N4 2500-line target (0.7.0 was 9380). The `foil.api` module and the call scope are the growth. The command bodies moved out of `cli.py` so concurrent in-process calls do not share a process-global identity. The count is reported, not enforced. (#112)
- The command surface is eleven top-level commands and twenty-nine actions. `journal` and `decide` are the two new actions. (#113)
- The command surface is twelve top-level commands and thirty-one actions. `fleet pause` and `fleet resume` are the two new actions. `mail list` gains `--sent`, and roster writes gain `--base REV`. (#115)
- Packaged Python is 10710 lines, above the N4 2500-line target (the #112 count was 10377). The journal module and one line at each fact the runner and the lifecycle already record are the growth. The count is reported, not enforced. (#113)
- Packaged Python is 11533 lines, above the N4 2500-line target (the #113 count was 10710). The delivery log, fleet pause, pointers, and the session list are the growth. The count is reported, not enforced. (#115)
- The command surface is fourteen top-level commands and thirty-three actions. `inbox` and `brief` are the two new actions. (#114)
- Packaged Python is 13882 lines, above the N4 2500-line target (the #117 count was 13407). `foil bridge`, `foil bridge install`, and `foil doctor` are the growth on top of the master. The count is reported, not enforced. (#116)
- Packaged Python is 12464 lines, above the N4 2500-line target (the #115 count was 11533). The one-level front-matter parser and the computed inbox and brief are the growth. The count is reported, not enforced. (#114)

## [0.7.0] - 2026-11-11

`foil --version` prints 0.7.0.

### Known limitations

- This release did not run the live e2e tier against any harness CLI. Built-in presets other than `fake` are marked unverified, and `docs/live-runs.md` has no rows. A wrong `start` or `turn` flag exits 127, and after three failed turns the seat is `paused`.
- If a seat's first turn hits `turn_timeout` before a session exists, the runner retries immediately, with no backoff, and does not pause. The default timeout is four hours; a role may set it as low as one second.
- A failed spawn can leave its worktree and branch behind. (#98)
- Packaged Python is 9380 lines, above the N4 2500-line target.
- A mid-goal upgrade from 0.6.x is not supported: the runner, plans, and presets differ. Kill every seat with the old `foil` (`foil seat kill --all`) before replacing the command on `PATH`. Then install 0.7.0, run `foil init`, and `foil seat join lead`. Do not resume a 0.6.x seat.

### Breaking

- **The operator is gone. Your own agent joins the fleet as its lead.** `foil seat join lead` makes the calling session the `lead` seat, with no window, and prints a short brief that names its instruction file and the fleet's board folder, the only folder in the store its file tools may write without a prompt. That file holds the lead skill in its joined form, without the launched lead's paragraphs, and the `joined` skill without its setup sections. The joined lead re-reads it after its harness compacts the conversation, not on every wake. The `operator` skill, its `Skill:` line in the `init` report, and the relay between you, an operator, and a launched lead are removed. The `init` pointer line is now `Run foil seat join lead, then read the file it names. My goal: <goal>.` A lead Foil launches in tmux still works, for running without an agent session. (#92)
- Outside the fleet, `foil send`, `foil post`, and `foil mail list` act as `lead` while a lead is joined, and as `user` otherwise. A joined lead asks you in its own chat; `foil send user` from it prints `foil: a joined lead asks in its own chat`. `foil` is a reserved seat name. (#92)
- **Seats run headless, one turn at a time. Foil types nothing into a pane.** A seat's window runs Foil's runner, which starts the harness once per turn: the first turn with the preset's `start` argv and the instruction text, every later turn with its `turn` argv on the same session and a wake prompt listing the new mail and posts. New mail or a post starts the seat's next turn; nothing else does. A turn that fails runs again after 30 seconds, 2 minutes, and 8 minutes, then the seat is `paused` and its reader gets mail from `foil`; `foil seat resume` retries it. A turn past its role's `turn_timeout` (default 4 hours) is stopped. The nudge line, its 200 ms Enter, and folder-trust handling are removed. (#92)
- Harness presets name `start` and `turn` instead of `command` and `resume`, with the whole-argument placeholders `{model}`, `{prompt}`, `{session_id}`, and `{permission}`, and `session_id = "generated"` or `"output"` with a `session_key`. A preset with `command` or `resume` is refused with a line that names the new keys. Every built-in preset except `fake` is marked unverified: none has been run live against its CLI. (#92)
- Room files are `room/v2`, with `wakes` in place of `nudged`. Rooms written by 0.6.3 still read. (#92)
- `foil seat list` states are `working`, `idle`, `paused`, `dead`, `killed`, and `joined`, and each line has the session id, or `-`, before the description. `--json` adds `session_id`, `turn_started`, and `last_exit`. (#92)
- A launched lead works in its own goal worktree, `worktrees/goal-<fleet>` on branch `foil/goal-<fleet>`, and its workers fork from that branch. (#92)

### Added

- `foil seat leave` ends the join once `board/handoffs/lead.md` is written, and stores the lead as `killed`, so a later join or spawn may take the seat. `seat kill`, `resume`, and `peek` on a joined lead say it has no pane, and `seat kill --all` leaves it. (#92)
- `foil mail wait [--timeout SECONDS] [--wake]` blocks until the caller's mailbox has something new: mail, or a room post that woke it. It prints the new items in the `mail list` format. Only `--timeout 0` marks them seen, so a wake the harness drops still shows on the next command. A seat that dies, including one that dies right after its spawn, becomes mail from `foil` once. A wake text names senders from file names `foil` could have written. `--wake` runs the joined lead's harness preset `wake` command once, without a shell, with the recorded session id and a line naming each sender and path, for a harness that does not resume on a finished background command. The preset is read from the global layer and the package only. The built-in `codex` preset has one. (#92)
- While a lead is joined, every other `foil` command run outside the fleet, except `foil view`, ends with `foil: N new for lead. Run foil mail wait --timeout 0.` on stderr when something is new. (#92)
- `foil seat list` and `foil view` show the joined lead as `joined`, with the running seats. (#92)
- A harness preset may set fixed, non-secret environment values with `set_env`. (#91)
- A harness preset may name a `wake` argv with `{session_id}` and `{text}`, which `foil mail wait --wake` runs for a joined lead. (#92)
- `foil seat renew NAME` gives a seat a fresh session on its role's next harness after it wrote `board/handoffs/<name>.md`, keeping its name, worktree, branch, and mailbox. A running seat is renewed after its current turn. (#92)
- Several goals at once: each fleet is one goal, and `foil seat list --all-fleets` and `foil mail wait --all-fleets` cover every fleet in the project. The README has a scheduled check. (#94)
- `status.md` may hold a `decisions` list, and `foil view` shows it. A fleet page starts with Needs you: open questions and paused or dead seats. (#92)
- The joined lead's brief names its session id. (#92)

### Changed

- The lead skill says nobody reads its pane: a question for the human goes in `status.md` `questions`, with `state: blocked` when the goal waits on it, and a `foil send user` line points at it. The lead and the workers do not use their harness's own prompt for asking the person at the keyboard. (#91)
- The built-in `claude` preset launches and resumes with `--disallowedTools AskUserQuestion`, and the `opencode` preset denies its `question` tool. (#91)
- `foil mail list` lists only files whose name `foil send` could have written, and takes the time and the sender from that name, not from the file's front matter. (#92)
- Mail from `foil` counts only when Foil wrote a matching size and SHA-256 digest under `run/foil/`, and a room file from `foil` wakes nobody, so a file written or replaced on the board cannot speak for Foil. (#92)

### Fixed

- `FOIL_FLEET` refuses `.`, so fleet tmux session names and `foil/goal-<fleet>` branches stay unique and valid. (#92)
- A renew that dies after updating the registry marks the renew pending and resets the runner record before writing the plan, so resume cannot run the new harness on the old session, including after an `output` preset's learned id. (#92)
- An `output` preset's learned session id is written to the runner record as soon as it appears, so a crash mid-turn no longer loses it. (#92)
- `foil seat renew` reserves the next harness and updates the seat in one registry write, and refuses a seat that is killed or changed under that lock. (#92)
- A first turn that hits `turn_timeout` before its session exists keeps its items and runs `start` again on a fresh generated id. (#92)
- The runner record drops absent delivered paths on save, and the oldest ones if it would otherwise exceed its size limit, so a long-lived seat cannot die on a 1 MiB write. (#92)
- `foil post --members NAMES` now also wakes the `@name` seats in the text when it opens a room. (#92)
- A task given with `foil seat spawn --task` is given again when the seat's runner stops during its first turn. (#92)

## [0.6.3] - 2026-10-31

`foil --version` prints 0.6.3.

### Changed

- Rooms are scoped. Only the lead and a caller outside the fleet open a room, and `foil post --members NAMES` names its members; without it, the members are every alive seat at that moment. A post wakes the room's members and its `@name` seats, not every seat that ever posted there. A worker replies with `--re` and asks the lead to open a room or bring in a seat. A room written by an earlier release has no members, so a reply there wakes only its `@name` seats; open a fresh room. A launched seat reads only the open rooms it is in or that name it. (#88)
- A room member whose last file in that room is a decline is not woken again until a post names it as `@name` or it posts again. (#88)
- `foil view` shows each room's purpose, members, and whether it is open or closed. (#88)
- The lead skill hands seats off at milestones (end of a round, an accepted design, the start of a coding phase), not only near a full context, and no longer mails a checkpoint into a running seat. A re-check after a fix checks the fix and the acceptance items that failed before, one seat runs the full suite once per round and the others read its result, and the lead ends its turn instead of polling, backing off when it must check. Seats write long output to files. (#88)

### Added

- `foil post --re PATH --members NAMES` changes a room's members and wakes only the seats it adds. `foil post --re PATH --close TEXT` closes a room, and a closed room refuses later posts. (#88)

## [0.6.2] - 2026-10-23

`foil --version` prints 0.6.2.

### Added

- The operator skill says when check-ins stop: the goal is done and reported, the fleet is stuck after one nudge, or a question waits on the human. The report that stops says so and names the condition, and a timer that drives the operator pauses on the same conditions. The interval is the operator's choice from the work, usually 5 to 20 minutes, a minute for a step expected to be that fast, and up to 30 minutes early in a long goal. (#83)
- The lead can answer the human with `foil send user`. That mail goes to `board/mail/user/` and nudges nothing; outside the fleet, `foil mail list` lists it. The operator skill reads it at each check-in. (#69)
- Each seat's git runs Foil's `pre-commit` and `pre-push` hooks, set through `GIT_CONFIG_*` in the seat's environment only, before the repository's own hooks. In the project's repository they refuse a commit outside the seat's worktree, and a commit or a push that adds the seat's home directory path, the hostname, a non-noreply git email outside a trailer, or a token. A repository's `reference-transaction` and `fsmonitor-watchman` hooks no longer run for seats. (#69)
- Spawn and `roster add`/`update` print a warning when a model is not in that harness's `models`, and still launch or write it. (#69)
- The skills describe a handoff for a seat near a full context: it writes `board/handoffs/<name>.md`, and the lead (or, for the lead, the operator) kills it and spawns a new seat from that file. (#69)

### Changed

- The lead treats a method, a cause, or a fix that arrives with the goal as a proposal a seat checks, and asks the human when the evidence contradicts it. It checks each result against its acceptance before accepting it, and a seat proposes the structure of the work when that is a choice. The operator relays the goal in the human's words and adds no method of its own.
- The operator clears a seat's folder-trust prompt itself, so the human no longer pre-trusts each path and a fleet can start unattended. It does so only when the seat is in `foil seat list`, the window and worktree come from the seat's registry record, the launch directory comes from its plan, the canonical path the prompt shows is that seat's own checkout, and the choice is unambiguous; then it peeks again. Every other dialog, now including a login prompt and a command or tool approval, is reported to the human and not answered. (#84)
- A `vX.Y.Z` tag publishes only after the CI workflow has succeeded for that commit. A run still going, a failed or cancelled run, and a commit with no CI run do not publish.
- The packaged personas are rewritten and much longer. Each now says who the seat is, what it owns and does not own, its rules, how it works, the shape of what it hands back, how it sounds, and its traps. The lead persona is now an overseer: it frames each decision, asks seats for independent proposals, weighs their evidence, settles conflicts with a task rather than a vote, and records what it chose and why. The persona descriptions `seat list` and `roster list` show are unchanged, except the lead's. The lead skill says the same: when seats' results disagree, the lead chooses by their evidence or writes the task that settles the point. The operator skill no longer names an outside persona catalog. (#80)
- The demos show the current `foil init` pointer and mail under `fleets/main/board/`. `docs/architecture.md` no longer names a version.
- The notes for issues #18, #42, and #66 are removed. The decisions are in `docs/requirements.md`.
- A room reply (`foil post --re`) wakes only the seats that wrote a waking post in that thread and the seats its text names as `@name`. A new post still wakes every other alive seat. (#69)
- Rotation over a role's pair list now counts that role's spawns in the fleet, stored in the registry's new `rotation` record, instead of its stored seat records. Every lead respawn takes the next entry, and an edited list starts again at its first entry. A fleet started before this change starts each role at its first entry. (#69)

## [0.6.1] - 2026-10-21

`foil --version` prints 0.6.1. This is the first release on PyPI: install with `uv tool install --upgrade foil-ai`.

### Added

- A release workflow publishes each `vX.Y.Z` tag to PyPI as `foil-ai`, using trusted publishing. CONTRIBUTING.md has the release steps. (#70)

## [0.6.0] - 2026-10-21

`foil --version` prints 0.6.0.

### Breaking

- **`foil init` deletes your old project settings files without reading them.** On every `foil init` that completes, including a same-checkout re-run, these project paths are deleted without being read and with no backup: `roles.toml`, `mapping.toml`, `harnesses.toml`, `harnesses/`, `templates/`, `skills/operator.md`, `skills/lead.md`, and `skills/worker.md`. A symlink is unlinked and not followed. An init that exits non-zero deletes nothing. Re-create a customized roster with an unflagged `foil roster` before `init`; that write is the one that survives. Re-apply any `--project` override after every `init`. Move an edited persona out of `templates/personas/` to `<root>/personas/<role>.md`, or to `<project folder>/personas/<role>.md` for one project, before `init`. `foil roster` does not re-create a persona.
- Inside a fleet, the lead can set `harness` and `model` only. Those write that fleet's `overrides.toml` and leave the global and project mapping in place. `roster add`, `add --from`, `remove`, `persona=`, and `worktree=` are refused with `foil: roles are outside the fleet only`. `permission=` is refused with `foil: permission is outside the fleet only`. `--project` is refused with `foil: --project is outside the fleet only`. A caller outside the fleet still runs them. (#66)
- The packaged harness model lists changed, and they are read live from the package. A project copy no longer freezes them, and `foil init` does not write one. Claude is now `sonnet`, `opus`, `haiku`, and `fable` (no longer `claude-sonnet-4-5` or `claude-opus-4-5`). Codex is now `gpt-6.1-sol`, `gpt-6-luna`, and `gpt-6-astra` (no longer `gpt-5.5`). Gemini adds `gemini-3-pro-preview` and `gemini-3-flash-preview` beside `gemini-2.5-pro` and `gemini-2.5-flash`. Grok is now `grok-4.7` (no longer `grok-4` or `grok-3`). OpenCode stays `anthropic/claude-sonnet-4-5` and `openai/gpt-5.5`: both are current `provider_id/model_id` entries on models.dev, which is where OpenCode's docs say its built-in names come from. Spawn still does not reject a model that is absent from a list.
- `foil init` no longer copies personas or the operator skill into the project folder. The report drops `Updated skills:` and `Skills: current`. It says `Wrote personas: none`. `Left personas:` listed only personas already in the project; it now lists every packaged persona. It prints a `Removed:` line for each project path it deleted, and says `Skill: <root>/skills/operator.md` when that file exists, otherwise `Skill: packaged <package path>`. The pointer line 0.5.4 told you to paste, `Read <project folder>/skills/operator.md and follow it. My goal: <goal>.`, names a file this `init` deletes. Paste `Read <root>/skills/operator.md and follow it. My goal: <goal>.` when that file exists, or the packaged path the report prints.
- Unflagged `foil roster add`, `update`, and `remove` now write the global layer instead of the project file, and they work before `init`. The project layer needs `--project`, which is new.

### Changed

- `foil view` titles the global page Settings, where the project page stays Project settings. A role's rotation is a row of unnumbered pair cards. A fleet override links each role to the settings page of the layer that role comes from, and the header Settings tab opens the project settings page inside a project and the global settings page outside one.
- Global settings are the settings. A project file is an optional override and a fleet file is an optional pair list. Lookup is packaged, then global, then project, then fleet. `foil init` writes missing global default roles. `foil view` serves `/settings` for that layer. `seat spawn` refuses a model-only override row when the pair list it replaces has more than one entry. (#66)

## [0.5.4] - 2026-10-21

`foil --version` prints 0.5.4.

### Changed

- `foil view` was reworked from a UX audit (#63). A board or post file opens on its own page, at the top and full width, with a link back and links to the files before and after it, instead of below the lists in half the width. A path not in the listing is now a 404. The fleet page lists seats first, grouped as Needs attention (dead), Running (alive), and Killed (folded), with links to filter by state, then `status.md` inline, then posts by thread and board files by folder, each with its modified time, then overrides and the attach command. The default mapping and a fleet's overrides show each role as one numbered list of harness and model pairs, with the entry the next spawn takes marked on the fleet page. Settings is titled Project settings. Column headers have info explanations, the header is one line of breadcrumbs, a seat page links to the seats before and after it, and the seat list fits a phone screen. Dead seats have their own colour.

## 0.5.3 - 2026-10-20

This release was withdrawn. Its changes ship in 0.5.4.

### Added

- `foil roster update ROLE harness=ID/MODEL,ID/MODEL` sets a role's whole harness list in one value, in the form `roster list` prints, so a role with more than one entry no longer needs `mapping.toml` edited by hand. A single id with no `/` on a one-entry role still keeps its model. `model` on a longer list is refused and names this form. (#55)
- A fleet's `overrides.toml` rows can name a `harness` as well as a `model`, and a role's rows rotate in spawn order like the mapping's. Inside the fleet, `roster update ROLE harness=...` writes them, so one fleet can move a role to another harness or to a list of pairs without changing the default mapping. (#55)
- `foil view` can be opened over Tailscale through `tailscale serve`. It still listens on `127.0.0.1` only. Under this machine's tailnet name it serves only requests Tailscale marks as from the login that owns the machine; Funnel traffic, tagged devices, and other users get an empty 403. (#48)

### Fixed

- `foil init` stores the origin remote without HTTP userinfo, and adopt matches that form. A token in the remote URL, or one git inserts through `insteadOf`, is not written into `project.json`.
- In `foil view`, an open info explanation closes on a click anywhere else or on Escape, not only on its own icon. (#54)
- The Installed column in `foil view` settings shows where it found each command, and its explanation says that it checks the viewer's own `PATH`, which a seat started from another shell may not share. (#54)

### Changed

- `foil view` serves one page for every project on the machine, so one viewer (and one launchd or systemd service) is enough for a host. It runs from any directory. The page opens on the project list; a project's pages moved under `/projects/<key>/`. A project whose recorded checkout is gone or moved is listed without a link. (#55)
- Inside the fleet, `roster update ROLE harness=...` now writes that fleet's `overrides.toml` instead of the shared `mapping.toml`, as `model` already did, and every row Foil writes there names the harness, so a later change to that role's default harness does not reach that fleet. `model` on a role with more than one entry is refused instead of putting every new seat of that role, on every harness in its list, on the same model. (#55)
- An `overrides.toml` with several model-only rows for one role now rotates through them instead of using only the last. Rows Foil writes are unaffected; this changes only a hand-edited file. (#55)
- `tests/test_view_browser.py` runs the `foil view` page in headless Chromium through Playwright, a new dev dependency, and checks the info pop-ups and the Copy button. CI installs Chromium for it. (#54)
- CI runs the unit and end-to-end tests as separate jobs at the same time instead of one after the other. Lint, build, and the wheel smoke test run in the shorter end-to-end job. The `Python 3.11` and `Python 3.12` checks now pass only when every job passed. (#54)
- `foil view` refuses a request with a loopback `Host` that carries `X-Forwarded-For`, `X-Forwarded-Host`, `Tailscale-User-Login`, or `Tailscale-Funnel-Request`, so a reverse proxy in front of it on this machine now gets an empty 403. (#48)
- `foil view` gives no raw view of a board file over 16 MiB. (#48)
- A `foil view` page build gives tmux at most 10 seconds in total, so a hung tmux call no longer holds one of the 8 build slots past the request. (#48)
- The Agents info text says that `foil seat archive` frees a killed seat's name and that an archived seat is not listed. docs/requirements.md now lists every info text, and a test checks that the page serves exactly those. (#48)
- The test suite runs in parallel by default with pytest-xdist, one worker per CPU. On a 4-CPU machine the full run drops from about 4.5 minutes to about 1.2 minutes. `-n 0` runs it in one process. (#52)

## 0.5.2 - 2026-10-19

This release was withdrawn. Its changes ship in 0.5.4.

### Added

- `foil view [--port N]` serves a read-only page for the project on `127.0.0.1`: the fleets and lessons, the three shared lists, and for each fleet its attach command, overrides, seats, board, and posts, with each seat's raw pane. It writes nothing and types nothing. Without `--port` it takes the first free port from 7460 to 7509. It refuses a non-loopback `Host`, a foreign `Origin`, and any method but GET and HEAD. A board file shows a 1 MiB preview and a raw view of the whole file, and no file is opened through a symlink. It has no login, so while it runs any local account can read it. The README shows how to keep it running under launchd or `systemd --user`. (#42)

### Fixed

- The first `foil seat spawn` in a new fleet (`FOIL_FLEET` set to a fleet with no registry yet) stored a different fleet id than the one it launched the window with, so that seat always read as `dead`. Spawn now creates the fleet's registry first.
- `foil seat peek` reports `foil: could not peek seat` when tmux fails during the window check, instead of `foil: unexpected error`.
- The operator skill tells the human `tmux attach -t '=<session>'`, so a gone `main` session does not attach to another fleet whose name begins with it.

## 0.5.1 - 2026-10-19

This release was withdrawn. Its changes ship in 0.5.4.

### Added

- The `foil init` report can end, just before the pointer line, with one line for the human that invites a GitHub star. It shows on the first `init` in a store, then at least 3 days later, then at least 14 days after that, and afterwards at most once per newer minor version, 30 days or more after the last one. `<root>/star.json` records those days per store, not per project, and the line does not name it; `"stop": true` silences it for good. The record is written after the rest of the report has been flushed, just before the line, and the line prints only when that write succeeded, so a store Foil cannot write never repeats it and an `init` that fails writes no record; a failed write does not fail `init`, and it leaves the store root's mode unchanged. Foil never stars, opens a browser, or reads a GitHub login. The package was already over the 2,500-line target; this adds about 70 lines to `init`, the one report every operator session reads. (#46)

### Changed

- The operator skill relays that line once, after the goal reaches `state: done`, and sets `"stop": true` when the human declines. The README invites a star in one line. Package metadata names the supported agent CLIs.

## 0.5.0 - 2026-10-18

This release was withdrawn. Its changes ship in 0.5.4.

### Breaking

- The roster is three shared lists in the project folder: `harnesses.toml`, `roles.toml`, and `mapping.toml`. Permission defaults to `auto`. `templates/<role>.toml` is not read. Several fleets can run on one repository and one checkout. `FOIL_FLEET` selects a fleet and defaults to `main`. Each fleet has its own board, posts, registry, and `overrides.toml` under `fleets/<id>/`. (#43)
- From inside the fleet, `foil roster update ROLE model=VALUE` writes that fleet's `overrides.toml` and leaves `mapping.toml` unchanged. The next spawn applies that model as the harness model flag. Resume still uses the model recorded on the seat. (#43)

### Upgrade from 0.4

Do this between goals. Do not resume a seat that was started on 0.4.

1. With 0.4 still on `PATH`, run `foil seat kill --all` in the project. A stale seat whose tmux window is already gone also counts.
2. Upgrade Foil. `foil --version` prints `foil 0.5.4`.
3. Run `foil init` in the project. It moves a project-root `board/` and `run/` under `fleets/main/` when that fleet's copies are absent or empty, and it rewrites those absolute prefixes inside that fleet's `run/`. It writes the three lists when they are missing. It does not read `templates/<role>.toml`.
4. Copy each role's harness, model, worktree, and permission from the old template file into `roles.toml` and `mapping.toml`. A list `init` just wrote uses `permission = "auto"` and omits `model`. Set `permission` from outside the fleet.
5. Lessons in `memory/` and seat worktrees stay. Spawn the lead again. `FOIL_FLEET` defaults to `main`, which is the lifted fleet.

### Fixed

- The init report lists a persona as available only when `roles.toml` has no row for it.
- `foil post` writes the current fleet's room. Another fleet's room stays unchanged.

## [0.4.5] - 2026-10-18

`foil --version` prints 0.4.5.

### Added

- `foil seat archive NAME` frees a killed worker's name so it can be spawned again. The old record is a prose file under `run/archive/`, and the registry schema stays 1. The worktree, branch, mailbox, plan, and instruction file stay. A dirty tree is left in place on purpose. `foil seat list` omits the archived seat. `foil seat list --archived` prints the stored worktree path and branch. `seat archive` holds the registry lock across its tmux probe. Spawn, kill, and resume re-read the registry under that lock before they write, so they do not put an archived seat back. A `display-message` failure proceeds rather than refuses. A first launch says older mail may be from an earlier goal when the seat is the lead or when that name already has an archive file. A normal worker's first launch does not, and a resume does not rewrite the sentence. (#32)

### Changed

- The command surface is eight top-level commands and twenty-two actions.

## 0.4.4 - 2026-10-18

This release was withdrawn. Its changes ship in 0.4.5.

### Added

- `foil post` writes one `room/v1` file under `board/room/<id>/` and types one nudge into every other alive seat. A seat whose stored state is empty still receives that nudge when the window check passes. An outside caller reaches every alive seat. `--re` writes a child in that thread and wakes the same set. `--decline` writes a child whose body is `decline`, stores an empty `nudged`, and types nothing. The package was already over the 2,500-line target; this is a thin wrapper beside mail. (#33)

### Changed

- The command surface is eight top-level commands and twenty-one actions.
- A nudge path under `board/room/` is read with `foil board read`. A launch whose prompt is the instruction file tells the seat to list `board/room` and read threads it has not answered. `foil post` types the same nudge as `foil send`, including the 200ms wait before Enter.
- The operator, lead, and worker skills say when to `foil send` and when to `foil post`. The task file is the brief. The result file is the report. A note wakes nobody. `foil post --re ""` is one stderr line, writes nothing, and types nothing.
- Onboarding names the dialog the operator may answer. An approval dialog is a folder-trust prompt, a login prompt, or a prompt that blocks the seat until someone approves it. An update dialog, a first-run dialog, and an opt-in are reported to the human and not answered. A previous `board/status.md` that already says `state: done` passes the first-run check only when `updated` changes. The first `foil init` with no eligible harness prints `foil: no harness installed` and writes nothing; a preset can be added only after the project folder exists. A dead first-run lead is cleared with `foil seat kill lead` before the check is spawned again. The sample `foil init` banner in the demos is labeled as an illustration from an older run. (#24)

## 0.4.3 - 2026-10-17

This release was withdrawn. Its changes ship in 0.4.5.

### Added

- A role template's harness is one ordered list of entries (`[[harness]]`, with `id` and an optional `model`). Spawn takes `entries[n % len(entries)]`, where `n` is the number of seat records already stored for that role, including killed seats, counted before the new seat is inserted. A failed launch writes no seat record, so a retry selects the same entry. One entry stays on that entry. The lead reuses one registry record named `lead`, so that count is 0 before the record exists and 1 before every later launch.

### Changed

- Resume and restart launch with the harness and model recorded on the seat. They do not reload the template list over that pair.
- `roster update` of `harness` or `model` edits a one-entry list and writes `[[harness]]`. On a longer list those two updates are refused and the file is left unchanged. Editing the list while a seat is alive is allowed. `roster remove` still fails while a seat of that role is not killed. Seat records stay, including killed ones.
- `roster list` and `roster show` report the harness list. JSON `harness` is the entries and JSON `preset` is one source per entry.

## 0.4.2 - 2026-10-16

This release was withdrawn. Its changes ship in 0.4.5.

### Fixed

- `foil send` waits 200ms after the nudge line before it sends Enter once. A harness that treats Enter inside a fast burst as an unsent paste was leaving that line in the input, both while the agent was working and while it was waiting. The message body is still never typed. Foil still does not read the pane or send Enter again. (#35)

## [0.4.1] - 2026-10-14

`foil --version` prints 0.4.1.

### Fixed

- Upgrading a 0.3.x project is kill, then upgrade, then `foil init`. Kill the fleet with the old `foil` (`foil seat kill --all`) before replacing the command on `PATH`; a stale seat whose tmux window is already gone also counts. A refused `foil init` creates nothing in the store. When seats remain, its message names them and that order, and says a stale seat also counts without claiming that one exists. When none remain, it says to run `foil init`. When the old `foil` is no longer on `PATH`, the message gives a version-pinned install into a separate tool directory (`UV_TOOL_DIR=DIR UV_TOOL_BIN_DIR=DIR/bin uv tool install "git+https://github.com/TiantianFlow/foil.git@v0.3.4"`, then `DIR/bin/foil seat kill --all`, or with pipx `PIPX_HOME=DIR PIPX_BIN_DIR=DIR/bin pipx install "git+https://github.com/TiantianFlow/foil.git@v0.3.4"`, then `DIR/bin/foil seat kill --all`), which does not replace the `foil` on `PATH`. It never says to move the directory aside. A move into a store that holds only a fresh skeleton succeeds. A collision names the stored entry that is already taken. A directory that is not a simple tree says that `board`, `run`, and `templates` must be real directories. A repository with no origin is adopted when one store record has a recorded path that is gone and a matching repo identity, such as the root commit. Otherwise init warns, names the orphan's path, and does not silently create a second empty project. A record is considered only when it could be this repository, and the warning does not stop init. After adopt or a legacy move, and only after `git worktree repair` succeeds, absolute paths in `run/registry.json`, `run/plans/`, and `run/instructions/` are rewritten to the store paths no matter what the old absolute prefix was, including the old checkout and the old `.foil/` directory, and a stale `FOIL_PROJECT` value in `run/plans/*.json` is rewritten to the current project key. That write is atomic. A failed repair leaves the stored paths unchanged. A later init finishes the full rewrite: the old store root or the old `.foil/` is mapped whenever that directory itself no longer exists, and the checkout recorded before the write is what detects a checkout that is gone. When the gitdir no longer names the old store, that folder is the project key of the recorded checkout. A 0.4.x command that finds an in-repo legacy `.foil/` prints that upgrade order instead of `foil: not initialized`. (#29)

## [0.4.0] - 2026-10-10

`foil --version` prints 0.4.0.

### Breaking

- Project state no longer lives in the repository. `foil init` creates `<store>/projects/<key>/` and writes nothing into the working tree, including no `info/exclude` entry. The store root is `$FOIL_HOME` when that is set, otherwise `$XDG_DATA_HOME/foil`, otherwise `~/.local/share/foil`. `<key>` is a readable slug of the realpath of the Git common dir plus a short hash, so the main checkout, a linked worktree, and a seat worktree share one folder. `project.json` records the repository path, the origin remote when there is one, and the creation time. Seat worktrees are `<store>/projects/<key>/worktrees/<label>`, and a seat's environment includes `FOIL_PROJECT`. (#23)
- `foil init` adopts one stored project whose origin remote matches and whose recorded path is gone, then runs `git worktree repair`. An in-repo `.foil/` with no live seat is moved into the store when that move is simple, which also requires `board`, `run`, and `templates` to be real directories. Otherwise init prints one instruction line and leaves the old directory in place. Both layouts are not supported together. (#23)
- A seat worktree no longer inherits the repository's folder trust. Each seat label needs that trust once per harness. `foil seat kill` still does not delete a branch or uncommitted work. A clean leftover worktree is removed with `git worktree remove`. (#23)

## [0.3.4] - 2026-10-07

`foil --version` prints 0.3.4.

### Changed

- An omitted permission, and `foil roster add` without `--from`, now default to `permission = "auto"`. `ask` remains the explicit choice, set from outside the fleet. The operator may send keystrokes only for an approval dialog (folder trust, login, or a prompt that blocks the seat until approved). Foil never interprets pane contents; it does not scrape a pane, decide a dialog is present, or send keys. (#25)
- In-fleet `foil roster add --from` refuses a file that asks for `ask`. (#25)

## [0.3.3] - 2026-10-02

`foil --version` prints 0.3.3.

### Changed

- `foil init` writes only the operator skill. The lead and worker skills are read from the package and inlined into the instruction file. An older `.foil/skills/lead.md` or `.foil/skills/worker.md` is left in place. (#18)

### Fixed

- `foil seat kill` on a dead seat whose stored window id now names another window no longer raises, and no longer stops `foil seat kill --all`. The seat is marked killed and the other window is left alone.
- A harness that exits at launch leaves a peekable pane. The seat window stays after the process exits, `#{pane_dead}` makes that seat dead, and `foil seat peek` prints the pane when it still carries this seat's markers. `foil seat kill` and `foil seat resume` remove that leftover window first.

## 0.3.2 - 2026-10-02

This release was withdrawn. Its changes ship in 0.3.3.

This release is documentation only. It publishes the survey of which
project files could move global (issue #18) and the architecture note on
worktree layout and where project state lives
([docs/architecture.md](docs/architecture.md), issue #19).
The two were developed on separate lines.
No product-code behavior changes.

### Added

- Documents the worktree layout (flat, one level, under `.foil/worktrees`; the lead uses the project checkout), where Foil's project state and the board live, and how harness session storage is global and keyed by working directory. (#19)

## 0.3.1 - 2026-10-01

This release was withdrawn. Its changes ship in 0.3.3.

[docs/requirements.md](docs/requirements.md) is the specification, and
[docs/plan-v0.3.1.md](docs/plan-v0.3.1.md) is the plan for this release.
This release shows the roster and the live fleet in the lists the operator
already runs and stops spawn typing into a new pane (issue #15), refreshes
the packaged skills on `foil init` and documents upgrading between goals
(issue #14), and gives each packaged persona its own judgment (issue #17).
The three were developed on separate lines.

### Added

- `foil roster list` and `foil roster show` print a role description and a preset source (`builtin`, `user`, or `invalid`). `foil seat list` appends the harness and model recorded at launch, and the template's current description. A registry written before `model` existed still loads. (#15)

### Changed

- `roster list` JSON `personas` is a list of `{name, description}` objects. The 0.3.0 shape was a list of strings. (#15)
- `foil seat spawn --task` writes the task as mail before launch and types nothing into the new pane. The first launch prompt names that mail file and tells the seat to read it first, so a lead spawned for a new goal does not take mail kept from an earlier goal as its task. Without `--task`, it tells the seat to run `foil mail list` and read its mail before it acts. (#15)
- Trust is once per harness per repository. A seat worktree inherits it. The operator asks once per harness id, including update dialogs, and again when a role moves to a new id. (#15)
- `foil init` prints its version first, replaces the three packaged skills when they differ from this version, and reports a built-in preset that a file in `.foil/harnesses` overrides. An instruction file names the Foil version that wrote it. Onboarding covers install-or-update and upgrading between goals. After `foil seat kill --all`, either case can occur, so check with `tmux ls`. If it lists any session, a named preset `env` variable comes from that server and is set with `tmux set-environment -g` before spawn. If it says no server is running, the next spawn starts a server from the caller shell. `PATH` comes from the spawning caller. (#14)
- The packaged personas gained specialization. A project that already ran `init` keeps its old persona files, because `init` never overwrites them. (#17)
- Package Python is 2,908 lines, up from 2,793 in 0.3.0. N4's 2,500-line target is not a hard limit. #15 adds 58 lines: shared helpers replaced the copied persona listing and the copied shown-text helpers, and what remains is the description and preset-source columns and writing the spawn mail before launch. #14 adds 39 lines for the skill refresh and the version and override lines in the init report. Naming the task mail in the first launch prompt adds 11, and the description scan and persona path check add 7. #17 changes no Python.

### Fixed

- A persona that is not valid UTF-8, or that cannot be opened, no longer makes `roster list`, `roster show`, or `seat list` fail. That role lists with an empty description. A preset file that cannot be read, including one that is not valid UTF-8, lists as `invalid`. A template that is not valid UTF-8, or that cannot be opened, no longer makes `seat list` fail. That seat lists with an empty description. (#15)
- A persona line that looks like a credential is never printed as a description by `roster list`, `roster show`, or `seat list`; the description is empty. A persona path that resolves outside `.foil/templates`, for example through a symlinked directory, is refused.

## [0.3.0] - 2026-09-30

`foil --version` prints 0.3.0.
[docs/requirements.md](docs/requirements.md) is the specification, and
[docs/plan-v0.3.0.md](docs/plan-v0.3.0.md) is the plan for this release.
This release adds mail and board reads (issue #12) and roster commands
(issue #10). Both were developed on separate lines and ship together as
0.3.0.

### Added

- `foil mail read`, `foil mail list`, `foil board read`, and `foil board list`.
  A seat in a worktree can call `foil mail` and `foil board` as project
  tools; some harnesses still ask for some commands. `mail read` takes an
  absolute path. JSON mail includes the `mail/v1` contract. JSON board
  output keeps list front matter as arrays. (#12)
- `foil mail list` rejects an unsafe seat id. An outside-fleet caller
  gets `foil: not allowed`.
- `foil roster` commands for managing role templates: `list` shows all templates and available personas, `show ROLE` displays one template's configuration, `add ROLE` creates a template from a TOML file, or from the persona of the same name, `update ROLE FIELD=VALUE` modifies a template field, and `remove ROLE` deletes a template (fails for lead/implementer/reviewer). Authority: outside the fleet and lead only (F21). (#10)
- `foil roster list` and `foil roster show` accept `--json` for structured output.
- `foil init` report now includes available personas (those without templates) with a note to use `foil roster add`.
- The operator skill teaches the roster commands, first-run roster exploration, and adding a role from a Foil template file.
- The lead skill teaches roster commands and how to provision new roles.

### Fixed

- An invalid field name and a missing `--from` path stay on one error line when that text contains a newline.
- A roster `harness`, `model`, or `persona` that starts with `-` is refused, so `expand_argv` cannot place it as a harness flag. A symlinked `.foil/board/mail` directory lists nothing.

### Changed

- The command surface is seven top-level commands and twenty actions: four mail and board reads, and five roster actions.
- Requirements F21 documents the five roster subcommands. It no longer says the roster is managed only by editing template files.
- Skills and seat instructions use `foil mail read` and `foil mail list` instead of direct mail file reads.
- The lead's generated instructions list the `foil roster` commands. Roster errors are one line. Roster writes are atomic and do not follow a template symlink.
- Only a caller outside the fleet may set `permission`, including `add --from` when the file's permission is not `ask`. Remove and a harness change fail while a seat of that template has a stored state other than `killed`. A string value on `roster update` that contains a quote, a backslash, or a control character is refused, and an in-fleet update that changes `permission` is rolled back.
- Package Python is 2,767 lines. N4's 2,500-line target is not a hard limit. The lines over the target are the mail, board, and roster modules this release adds.

### Upgrading

`foil init` does not replace an existing project's `.foil/skills/`. A project upgraded from 0.2.2 keeps the old lead, operator, and worker skills, so it does not get the mail, board, or roster guidance. Move `.foil/skills/lead.md`, `.foil/skills/operator.md`, and `.foil/skills/worker.md` aside, or delete them if they were never edited. Run `foil init` again, and re-copy any user-level copy of the operator skill. New and resumed seats then get the new text.

## [0.2.2] - 2026-09-30

`foil --version` prints 0.2.2.
[docs/requirements.md](docs/requirements.md) is the specification, and
[docs/plan-v0.2.2.md](docs/plan-v0.2.2.md) is the plan for this release.
The lead keeps a checklist in `status.md` of what is done and what is
left, and the operator reports that checklist. No command, flag, or
contract version was added.

### Changed

- Once the lead has a plan, the `status/v1` body holds a `## Checklist` of `- [ ]` and `- [x]` items. An item starts with its task id when it has one. `state: done` means every item is ticked. The front matter is unchanged, and Foil does not read the body.
- The lead skill says how to keep the checklist. The operator skill says to report it at each check-in and whenever the human asks, quoting the file rather than the pane.
- Both READMEs and both demos describe the checklist. The scenario 1 status sample includes a ticked checklist.

### Upgrading

`foil init` does not replace an existing project's `.foil/skills/`. A project upgraded from 0.2.1 to 0.2.2 keeps the old lead and operator skills, so it does not get the checklist. Move `.foil/skills/lead.md` and `.foil/skills/operator.md` aside, or delete them if they were never edited. Run `foil init` again, and re-copy any user-level copy of the operator skill. New and resumed seats then get the new text.

## 0.2.1 - 2026-09-29

This release was withdrawn. Its changes ship in 0.2.2.

[docs/requirements.md](docs/requirements.md) is the specification, and
[docs/plan-v0.2.1.md](docs/plan-v0.2.1.md) is the plan for this release.
Onboarding is a sentence the human gives a coding agent. The agent
installs Foil, reads the `foil init` report, and starts the fleet.
No command or flag was added.

### Added

- `foil init` reports every installed eligible harness, in id order. The order is ascending Unicode code point of the id, case preserved: a tiebreak, not a ranking. `fake` is never eligible. A user preset that reuses a built-in id counts once. `lead` and `implementer` get the first installed id. `reviewer` gets the second when one exists, and the first otherwise. The report counts the distinct harness ids stored in the three templates. Two ids can still run the same program or model; set model on a template to choose one. It names what was written and what was left alone, and explains `ask` and `auto`. One invalid user preset is skipped and named; it does not abort `init`.
- Candidate personas: `documentation-writer`, `domain-designer`, `memory-curator`, `researcher`, and `verifier`. `init` copies every packaged persona and still writes only the three default templates. It overwrites nothing.
- Seats inherit `HOME` as well as `PATH`. A preset's `env` still names any further variables. The value is forwarded at launch and is not stored in the plan.
- A seat's instruction file includes its persona's text.
- The operator skill describes the template fields, the candidate catalog, and a few principles for picking a harness and a model. It tells the operator to peek after a resume, not only after a spawn.

### Changed

- A seat whose persona file is missing fails to spawn or resume with an error that names the file. `foil seat resume` with no name names each seat it could not restart, restarts the others, and exits 1.
- A fresh `init` used to pick `grok` first when several CLIs were installed. It now picks the first id in code-point order, so `claude` is first when it is installed. Re-creating the templates uses that new order.
- Both READMEs lead with the one sentence the human gives their coding agent. The by-hand commands stay as a second section. The agent asks the human to run each harness once in this repository and accept its folder-trust prompt as well as its first-run and opt-in dialogs, because trust is per folder, or to confirm that is already done, before the first spawn.
- [CONTRIBUTING.md](CONTRIBUTING.md) has a self-review to run before asking for review, and a new [AGENTS.md](AGENTS.md) points coding agents to it.
- Earlier documentation that had not been released: both READMEs carry the product's two names, the "loyal opposition" tagline, three problems Foil solves compared with a single agent session, a labeled diagram, how Foil is built, and badges for Python, platforms, and runtime dependencies. A demo per language ([docs/demo.md](docs/demo.md), [docs/demo.zh-CN.md](docs/demo.zh-CN.md)). [docs/architecture.md](docs/architecture.md) matches the scan, the persona copy, the inlined persona, and the launch environment.

### Known issues

- Claude Code, and any CLI that asks whether to trust a folder, waits on that prompt in a folder it has not trusted, and a waiting seat looks like a working one. Run the CLI once in the repository and accept the prompt before the first fleet.
- The live tier, pointed at Codex, passed two of six scenarios. The other four stopped on Codex's workspace-trust prompt in a fresh directory.
- The Claude Code operator-skill path (`~/.claude/skills/foil-operator/SKILL.md`) has not been checked by hand. The table still says no. The pointer line is the path that does not depend on that check.
- A harness's own first-run or opt-in dialog can still stop a seat, including after `foil seat resume`. The docs now say to dismiss those dialogs before the fleet starts, and to peek after a resume.
- With `permission = "auto"`, a Claude Code seat can still stop on Claude Code's own command-approval prompt. Peek new seats, and answer the prompt in that window.

## [0.2.0] - 2026-09-27

The command surface is `foil init`, `foil seat`, `foil send`, and
`foil memory`. `foil --version` prints 0.2.0.
[docs/requirements.md](docs/requirements.md) is the specification, and
[docs/plan-v0.2.0.md](docs/plan-v0.2.0.md) is the plan for this release.

### Added

- Templates for `lead`, `implementer`, and `reviewer`, and harness presets for `claude`, `codex`, `gemini`, `opencode`, `grok`, and `fake`.
- A Git worktree and `foil/<seat>` branch for seats whose template asks for one. Killing a seat leaves the branch and the worktree in place.
- Board mail. `foil send` writes the file, then types one nudge line: the sender and the mail path. The body is never typed.
- Generated instruction files, project memory, and the operator, lead, and worker skills. Each seat's first launch prompt carries its full instruction text, including its role skill.
- An onboarding path in both READMEs and the operator skill: install, `foil init` (which prints the operator's pointer line and the permission setting), a first-run check with the lead, then the goal. Persistent harness install paths are marked unverified.
- Operator scenarios that run against the fake harness, and the same scenarios against a real harness CLI when `FOIL_E2E_LIVE=1`. The default test run skips the live tier.
- [docs/architecture.md](docs/architecture.md) and a text walkthrough in [docs/demo.md](docs/demo.md). This changelog, the contributor guide, and the documentation index.

### Removed

- The 0.1 roster, catalog, status, doctor, dispatch, and mailbox commands, and the skills that described them.
- The 0.1 design documents. They remain at the v0.1.1 tag.

### Changed

- `foil seat list` reports `alive`, `dead`, or `killed`. A seat is alive only while a tmux window still carries its fleet and seat markers. Foil does not interpret pane text.
- `foil seat resume` restarts dead seats with the harness named by the template now.

### Live runs

Both runs used grok (`FOIL_E2E_LIVE=1 uv run --frozen --extra dev pytest tests/e2e -m e2e_live`).

- With the default `permission = "ask"`: 2 of 6 scenarios passed. Scenarios 1, 3, 4, and 5 timed out after 600 seconds. The run left no pane captures, but the same scenarios passed once seats ran with `auto`, so the seats were most likely waiting for approval.
- With `permission = "auto"`: 5 of 6 passed. Scenario 3 (resume after the tmux session dies) timed out: the resumed lead stopped on grok's own "Help improve Grok" opt-in dialog, not on a Foil or tool-approval prompt.

### Known issues

- A harness's own first-run or opt-in dialog can stop a seat, including after `foil seat resume`. Check new and resumed seats with `foil seat peek`.
- A seat's persona is referenced by path in its instructions rather than included in the text.
- Persistent install paths for the operator skill are unverified for every harness; the pointer line works everywhere.

## [0.1.1] - 2026-09-25

### Changed

- In an empty directory, run `git init` before `foil init`, so later
  commands find this project's only live fleet. `foil init --help`, the
  README, and the skills now say so. (#4)
- The skills no longer claim that `--seat` alone fails; lifecycle commands
  default to this project's Foil state and its only live fleet. (#4)
- A new end-to-end test follows the README Quick Start with fake agents on
  the real `foil` CLI.

### Known issues

- The package metadata and `foil --version` still report 0.1.0.

## [0.1.0] - 2026-08-27

First release. Foil runs a fleet of local CLI agents ("seats") in tmux,
with mail and status kept in files on disk.

- `foil init` sets up an existing Git repository or an empty directory:
  eight role templates, a starter seat roster in `.foil/seats.toml`, and
  an empty fleet.
- A lead-owned fleet: `foil seat spawn`, `list`, `inspect`, `stop`,
  `remove`, and `wake`. Only the lead, or a caller outside the fleet, can
  change membership.
- Seat recipes with `foil seats list`, `show`, and `set`. Built-in presets
  for `grok` and `opencode`; other CLIs join through a declarative profile.
- Worker seats get their own checkout by default: a local clone of the
  project, or a `git worktree` of another repository with `--from`.
- A durable file mailbox with an opt-in tmux wake: `foil send-message`,
  `ack-message`, and `message-status`.
- Shared notepads and reviewed memory lessons.
- `foil status`, `poll-status`, and `resume` (live tmux first, then the
  CLI's own session, then a fresh start), plus `doctor`, `dispatch`,
  `set-state`, and `catalog-list`/`catalog-map` for local persona files.

[0.7.4]: https://github.com/TiantianFlow/foil/releases/tag/v0.7.4
[0.7.3]: https://github.com/TiantianFlow/foil/releases/tag/v0.7.3
[0.7.2]: https://github.com/TiantianFlow/foil/releases/tag/v0.7.2
[0.7.1]: https://github.com/TiantianFlow/foil/releases/tag/v0.7.1
[0.7.0]: https://github.com/TiantianFlow/foil/releases/tag/v0.7.0
[0.6.3]: https://github.com/TiantianFlow/foil/releases/tag/v0.6.3
[0.6.2]: https://github.com/TiantianFlow/foil/releases/tag/v0.6.2
[0.6.1]: https://github.com/TiantianFlow/foil/releases/tag/v0.6.1
[0.6.0]: https://github.com/TiantianFlow/foil/releases/tag/v0.6.0
[0.5.4]: https://github.com/TiantianFlow/foil/releases/tag/v0.5.4
[0.4.5]: https://github.com/TiantianFlow/foil/releases/tag/v0.4.5
[0.4.1]: https://github.com/TiantianFlow/foil/releases/tag/v0.4.1
[0.4.0]: https://github.com/TiantianFlow/foil/releases/tag/v0.4.0
[0.3.4]: https://github.com/TiantianFlow/foil/releases/tag/v0.3.4
[0.3.3]: https://github.com/TiantianFlow/foil/releases/tag/v0.3.3
[0.3.0]: https://github.com/TiantianFlow/foil/releases/tag/v0.3.0
[0.2.2]: https://github.com/TiantianFlow/foil/releases/tag/v0.2.2
[0.2.0]: https://github.com/TiantianFlow/foil/releases/tag/v0.2.0
[0.1.1]: https://github.com/TiantianFlow/foil/releases/tag/v0.1.1
[0.1.0]: https://github.com/TiantianFlow/foil/releases/tag/v0.1.0
