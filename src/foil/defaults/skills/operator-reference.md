# Operator reference

The long procedures of the operator skill, in the folder of `operator.md`. Read a section when the skill names it.

## Install the pstack methods

pstack is an MIT-licensed set of agent skills for rigorous development, in the `pstack` folder of `https://github.com/cursor/plugins`. Foil's lead names its methods in briefs, and the worker skill says how a seat runs one. For each harness the roster uses, check first and install only what is missing. When you ask, tell the human that about sixty skills, some with short generic names such as `how` and `tdd`, land in a folder every session of that harness reads. Show the human the commands, then run them, or let the human run them:

| Harness | Installed when | Install |
|---|---|---|
| Claude Code | `claude plugin list` shows `pstack@cursor-plugins` | `claude plugin marketplace add cursor/plugins`, then `claude plugin install pstack@cursor-plugins` |
| Grok | the Claude Code row holds, since Grok's documentation says it reads Claude Code plugins | as Claude Code; without the `claude` command, tell the human and skip |
| Codex, OpenCode | `~/.agents/skills/principle-attack-the-premise/SKILL.md` exists | clone once, then link the skills into `~/.agents/skills` |
| Antigravity | `~/.gemini/skills/principle-attack-the-premise/SKILL.md` exists | clone once, then link the skills into `~/.gemini/skills` |

The clone, skipped when `~/.local/share/pstack` already exists, then the links, with `SKILLS` set to that harness's folder. The links are safe to run again and skip a folder of the same name that is already there:

```text
git clone --depth 1 --filter=blob:none --sparse https://github.com/cursor/plugins.git ~/.local/share/pstack
git -C ~/.local/share/pstack sparse-checkout set pstack
SKILLS=~/.agents/skills    # ~/.gemini/skills for Antigravity
mkdir -p "$SKILLS"
for d in ~/.local/share/pstack/pstack/skills/*/; do t="$SKILLS/$(basename "$d")"; [ -e "$t" ] && [ ! -L "$t" ] || ln -sfn "${d%/}" "$t"; done
```

Update with `claude plugin marketplace update cursor-plugins` and `claude plugin update pstack@cursor-plugins`, or with `git -C ~/.local/share/pstack pull` followed by the link loop again. These folders were read from each harness's documentation and not tested on every version. On Codex, OpenCode, and Antigravity, each session may list every linked skill's description, which adds to every seat's context. When the human declines, skip this step: seats work without the methods.

## Lifecycle target

When a webhook can wake you, set the target with `foil fleet target set URL`. `foil fleet target secret` turns signing on and prints the path only. The default header is `Foil-Signature`. An optional argument overrides it: `foil fleet target set URL HEADER`. Completion, failure, decision, and fleet-done are sent. Ordinary journal events, including turn_end, retry, and leave, are stored and not sent. The payload has no logs and no credentials. A failed send stays in `foil inbox`. Core does not POST a record again after attempted is true. Replay is your POST of the stored payload. There is no automatic retry.

## The viewer

The Bridge is an optional preview. If `foil-bridge` is on `PATH` and the human agrees, run `foil bridge install`; do not push it. Show the address it prints, and load the unit once they agree. For another device, use its `tailscale serve` line. On a seat's page the human can mail it. A worker's lead learns on the next wake, and nobody is woken. A question answered there or on the page shows the first answer.

If `foil init` printed the `For the human:` star line, tell the human that line once, after a goal reaches `state: done`. Never act on it. When the human declines, set `"stop": true` in `star.json` in the store root, two levels above the `Project folder:` path.

## Harness permissions

These rules were read from each harness's documentation and not tested on every version:

| Harness | Setting |
|---|---|
| Codex | `prefix_rule(pattern=["foil"], decision="allow")` in a file under `~/.codex/rules/`, and the board folder in `writable_roots` under `[sandbox_workspace_write]` in `~/.codex/config.toml` |
| Claude Code | `"permissions": {"allow": ["Bash(foil:*)"], "additionalDirectories": ["<project folder>/fleets/<fleet>/board"]}` in `~/.claude/settings.json`, and `"sandbox": {"excludedCommands": ["foil"]}` when its sandbox is on |
| Grok | `{ action = "allow", tool = "bash", pattern = "foil *" }` in its permission rules, and the board folder as the only store path its file tools may write |

## Picking a harness and a model

Describe each role by what it needs, and keep model names in the roster, not in a brief. Give the lead a small, capable model with a long context at moderate reasoning effort, because it runs every turn of the goal and buys hard judgments from its advisors. Give the `architect` and the `requirements-analyst` the strongest reasoning model, used for a few turns at a time. Give exploration, implementation, and verification an economical model that calls tools reliably. Keep the reviewer off the implementer's harness when two eligible harnesses are installed. Give a large context to roles that read a lot. Use a model id that harness lists. Set a role's reasoning effort in its entry as `#EFFORT`, as in `harness=ID/MODEL#high`; which levels a model accepts is that harness's, so take the level from its docs. To ride out a spent plan or an unstable provider, list a backup model on the same harness after the main one, as in `harness=ID/MAIN,ID/BACKUP`: a seat whose model fails two turns in a row moves that turn to the next model on its harness, keeps its session, and tries its own model again after 30 minutes.
