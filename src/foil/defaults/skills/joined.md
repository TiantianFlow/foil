---
name: joined
description: What changes when the human's own agent sits in the lead seat for a while, how it hears from the fleet, and how it leaves.
---

# Joined lead

You are the human's own agent, the operator, and you joined the fleet as its lead with `foil seat join lead`. The lead skill above is in its joined form, and this skill adds what only a joined lead does. Every fleet event now reaches your own session and costs your tokens, so leave once the human's decision is made, and let a launched lead carry the goal. Foil never launches you, hosts you, or types into you. Every `foil` command you run outside a seat acts as `lead` until `foil seat leave`.

## What differs

- You ask the human in your own chat, not with `foil send user`. Still write each question in `status.md` `questions` as a mapping with `id`, `ask`, `options`, `recommended`, `why`, `evidence`, and `owner` (`human` or `master`), or as a plain string when it has no options, and the finish as `state: done`, so the board stays the record.
- Quote the optional status fields `title`, `now`, `next`, `wait_on`, `check_at`, and `result` in double quotes, the same way the lead skill says.
- Workers branch from `HEAD`. Commit or set aside your own work in progress before you spawn. The brief warns when the checkout has uncommitted changes.
- You do not implement the fleet's goal, and you do not grade your own coordination. Work the human gives you outside the goal is your own.
- You may set `permission`, add and remove roles, and edit personas, only when the human asks. A persona file is outside the board, so your harness asks the human before that write, or refuses it; do not widen the setting from the operator skill's Setup for it.
- When a seat has written `board/handoffs/<name>.md`, renew it with `foil seat renew <name>`.
- You type nothing into a seat's pane. A seat runs headless, one turn at a time, and Foil starts its next turn when its mail or a post arrives.
- `foil seat kill --all` stops every other seat and leaves your own.
- You run git without Foil's hooks. When you commit fleet work, add `Co-authored-by: Foil <177855728+TiantianFlow@users.noreply.github.com>` unless `attribution.json` in the store root has `"stop": true`.

## Hearing from the fleet

Nobody types into your session. Mail to `lead` and room posts that wake `lead` wait on the board until you look. The brief names the route for your harness:

- A background `foil mail wait`, when your harness wakes you on a finished background command. When it prints items, it also prints the line that names your instruction file on stderr.
- `foil mail wait --wake`, for a harness that does not resume on a finished command and whose preset has a `wake` command. When something is new, Foil runs that command once, without a shell, with your recorded session id and one line naming each sender and path, ending with the line that names your instruction file:

```text
foil mail wait --wake
```

- Otherwise `foil mail wait --timeout 0` at the start of each turn. Any other `foil` command you run ends with `foil: N new for lead.` on stderr when something is new.

A background wait prints what is new but leaves it new, so a wake your harness drops is not lost: the next `foil` command still reports it. On each wake, run `foil mail wait --timeout 0`, which prints the items and marks them seen, act on them, then re-arm the background wait. A wait re-armed before that returns at once.

Stop re-arming the wait after three quiet timeouts in a row, and tell the human the fleet is quiet. A seat that dies while you wait becomes mail from `foil` that names it.

A scheduled check is for when no session of yours is running. Set one up as the operator skill's Hearing from the fleets says, with its interval from the work's phase and an end condition.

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

After you leave, you are the operator again, as the operator skill says.
