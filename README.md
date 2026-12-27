# Foil · 运筹
[Apache-2.0](LICENSE) · [PyPI](https://pypi.org/project/foil-ai/) · [中文](https://github.com/TiantianFlow/foil/blob/main/README.zh-CN.md)

**Your agents' loyal opposition.**

Foil is an open-source command-line tool that runs a team of coding agents in tmux for developers who want several agents working in one Git repository while they keep one conversation with the agent they already use. It turns a failing test into an implementer on the fix and a fresh reviewer on the patch.

As of December 14, 2026, Foil has [21 GitHub releases](https://github.com/TiantianFlow/foil/releases), most recently v0.7.5 on December 13, 2026 UTC.

The [demo](https://github.com/TiantianFlow/foil/blob/main/docs/demo.md) follows one such run: you tell your agent to fix subtraction where the test expects addition. It starts a lead, the lead gives the fix to a worker, and a reviewer checks the branch before the lead merges. A decision that needs you comes back through the same agent.

Each goal runs the stages of a software team. Seats explore the facts, requirements, and options; a reviewer attacks the proposed design before the lead chooses it; implementers build against it; and a reviewer tries to break the whole result before the lead merges. A small, clear fix skips straight to building. With your agreement, your agent installs the pstack methods so the lead can ask a seat for a named method, such as an adversarial review or a test-first fix. The lead decides at each step from the seats' evidence and writes no code itself. The cycle is built to converge. After two failed rounds on one piece of work, the lead sends no third fix of the same kind: it has a seat test what the fixes assumed, removes the whole class of failure, or asks you. A reviewer blocks on what the change broke, such as an unmet requirement, a bug a user would hit, or a failing check, not on taste or on a problem the base already had unless the change copies or newly reaches it. A scheduled job first checks its tools, sign-ins, and inputs and names what is missing, and one that fails twice the same way stops until you say what would fix it.

## A person, one agent, a fleet

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://github.com/TiantianFlow/foil/raw/main/docs/images/cycle-dark.png">
  <img alt="Foil's development cycle: your personal agent starts a lead for each goal; the lead hands each task to a packaged role, with a pstack playbook when installed, through explore, decide, build and challenge; checks run before merge; the fleet reports back to your agent by webhook, and you approve the merge." src="https://github.com/TiantianFlow/foil/raw/main/docs/images/cycle-light.png">
</picture>

You keep talking to the agent you already use, such as Grok Bot. It starts a lead for each goal, and the lead hands every task to a role, from the cycle roles Foil packages or a new one the role designer drafts for you, and, once you agree to install pstack, a playbook from its methods. The fleet reports back to your agent by webhook, and nothing merges until you say yes.

A spent plan or an unstable provider does not stall a goal. Give a role a backup model on the same CLI, and a seat whose model fails two turns in a row carries on with the backup in the same session, then tries its own model again 30 minutes later.

## Get started

You need Python 3.11+, Git, tmux 3.2+, and one supported, logged-in agent CLI. Give your agent this sentence in this repository:
```text
Install Foil from https://github.com/TiantianFlow/foil, onboard this repository with it, and start a fleet. My goal: <goal>.
```
It installs Foil and starts the `lead`. `foil init` writes a roster that can staff the whole cycle, `implementer`, `reviewer`, `researcher`, `requirements-analyst`, `architect`, `ux-designer`, `verifier`, and `role-designer`, into the default mapping in `mapping.toml` and the role templates in `roles.toml`. Run each CLI once yourself and accept its update, first-run, and opt-in prompts; it leaves those for you. `auto` on the lead alone does not let the workers run unattended, so read [Limits](#limits) before launching unattended work.

Your agent stays your operator: it starts a lead for each goal, brings you the lead's questions, and merges when you agree, while the lead runs the goal and its seats do the work. Your agent can join the lead seat for a while when you want to steer a decision yourself, but every fleet event then costs its own tokens, so joining is optional and it leaves once that decision is made.
### By hand

Run `uv tool install --upgrade foil-ai`, `foil init`, and `foil roster list`. If `board/status.md` already exists, note its `updated` value, then run `foil seat spawn lead --task "the goal"` and `foil mail wait`.
### If nothing happens

Run `foil seat list`; [the recovery guide](https://github.com/TiantianFlow/foil/blob/main/docs/operating.md#if-nothing-happens) covers `peek`, retries, login, quotas, and resume.
## Watching from outside
Pick the interval from the work's phase. Use a frequent check only for a few hours of active work, never more than a day; once the work waits on something long, back off, and give the schedule an end condition, and delete it once that holds. For example, replace the placeholders and schedule this line:
`0 * * * * cd REPO && PATH=YOUR_PATH foil mail wait --all-fleets --timeout 0 >> HOME_DIR/foil-inbox.log 2>&1`
To see where a fleet's loop wastes rounds, such as which piece of work keeps failing or which role rarely passes, run `python3 scripts/board_audit.py BOARD` from a Foil checkout, and run it again after you change a role to compare. The packaged `role-designer` turns that evidence into a proposed role change, or drafts a new role when the work needs one; [the operating guide](https://github.com/TiantianFlow/foil/blob/main/docs/operating.md#watching-from-outside) has both.
## Limits
Foil is cooperative protection for seats that follow instructions, not isolation from a hostile process. Seats run with your authority; an omitted permission runs unattended, and `auto` may disable its harness sandbox. Git hooks check private text and worktree boundaries on a best-effort basis.
Screens are never interpreted, scraped, or typed into; only a preset's session id is read from output.
## Learn more
[Operating guide](https://github.com/TiantianFlow/foil/blob/main/docs/operating.md) · [Architecture](https://github.com/TiantianFlow/foil/blob/main/docs/architecture.md) · [MCP](https://github.com/TiantianFlow/foil/blob/main/docs/mcp.md) · [Docs index](https://github.com/TiantianFlow/foil/blob/main/docs/README.md)
[Contributing](https://github.com/TiantianFlow/foil/blob/main/CONTRIBUTING.md) · [Changelog](https://github.com/TiantianFlow/foil/blob/main/CHANGELOG.md)

If Foil saves you time, [a star](https://github.com/TiantianFlow/foil) helps others find it. That is all it asks for.

Launched seats add `Co-authored-by: Foil <177855728+TiantianFlow@users.noreply.github.com>` to their commits. To turn this off, set `"stop": true` in `attribution.json` in Foil's store root (`$FOIL_HOME`, otherwise `$XDG_DATA_HOME/foil`, otherwise `~/.local/share/foil`).
