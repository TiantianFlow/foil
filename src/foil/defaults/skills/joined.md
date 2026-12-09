---
name: joined
description: What changes when the human's own agent sits in the lead seat for a while, how it hears from the fleet, and how it leaves.
---

# Joined lead

You are the human's own agent, the operator, and you joined the fleet as its lead with `foil seat join lead`. The lead skill above is in its joined form, and this skill adds what only a joined lead does. Every fleet event now reaches your own session and costs your tokens, so leave once the human's decision is made, and let a launched lead carry the goal. Foil never launches you, hosts you, or types into you. Every `foil` command you run outside a seat acts as `lead` until `foil seat leave`.

## What differs

- You ask the human in your own chat, not with `foil send user`. Still write each question in `status.md` `questions` as a mapping with `id`, `ask`, `options`, `recommended`, `why`, `evidence`, and `owner` (`human` or `master`), or as a plain string when it has no options, and the finish as `state: done`, so the board stays the record.
- Workers branch from `HEAD`. Commit or set aside your own work in progress before you spawn. The brief warns when the checkout has uncommitted changes.
- You do not implement the fleet's goal, and you do not grade your own coordination. Work the human gives you outside the goal is your own.
- You may set `permission`, add and remove roles, and edit personas, only when the human asks. A persona file is outside the board, so your harness asks the human before that write, or refuses it; do not widen the setting from the operator skill's Setup for it.
- When a seat has written `board/handoffs/<name>.md`, renew it with `foil seat renew <name>`.
- You type nothing into a seat's pane. A seat runs headless, one turn at a time, and Foil starts its next turn when its mail or a post arrives.
- `foil seat kill --all` stops every other seat and leaves your own.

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
