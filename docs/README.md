# Foil documentation

| Document | What it is |
|---|---|
| [requirements.md](requirements.md) | What Foil must do. The only requirements document. |
| [plan-v0.2.0.md](plan-v0.2.0.md) | The plan for 0.2.0: the gaps between the previous code and the requirements, and the action items that close them. |
| [plan-v0.2.1.md](plan-v0.2.1.md) | The plan for 0.2.1: AI-native onboarding, the harness report, candidate roles, and the gaps 0.2.0 carried forward. |
| [plan-v0.2.2.md](plan-v0.2.2.md) | The plan for 0.2.2: a progress checklist in the lead's status file, and the operator's report from it (issue #11). |
| [plan-v0.3.0.md](plan-v0.3.0.md) | The plan for 0.3.0: mail and board reads (issue #12) and roster commands (issue #10). |
| [plan-v0.3.1.md](plan-v0.3.1.md) | The plan for 0.3.1: the roster and the live fleet in `roster list` and `seat list`, and seats that start behind a harness dialog (issue #15), upgrading between goals (issue #14), and persona detail (issue #17). |
| [architecture.md](architecture.md) | Components, data flow, and module boundaries of the implementation. |
| [operating.md](operating.md) | Setup and operation: first-fleet onboarding, roles and models, schedules, recovery, webhooks, upgrades, board mechanics, the Bridge, and limits. |
| [operating.zh-CN.md](operating.zh-CN.md) | The Chinese operating guide, covering the same setup and operating procedures. |
| [mcp.md](mcp.md) | How to add the Foil MCP server on this machine and from another machine, and how a webhook wakes a client. |
| [mcp-client.md](mcp-client.md) | The skill a client loads: speak as the human to the master, and do not act as the master. |
| [live-runs.md](live-runs.md) | The latest result of each live-tier scenario for each harness CLI, with that CLI's version. The live tier writes it. |
| [demo.md](demo.md) | A real run, from `foil init` to a merged fix, replayed from the end-to-end suite. Linked from the English README. |
| [demo.zh-CN.md](demo.zh-CN.md) | The same demo in Chinese. Linked from the Chinese README. |

Outside this folder: [README.md](../README.md) for users,
[SECURITY.md](../SECURITY.md) for reporting a vulnerability,
[CONTRIBUTING.md](../CONTRIBUTING.md) for contributors,
[CHANGELOG.md](../CHANGELOG.md) for release history, and
[AGENTS.md](../AGENTS.md) for coding agents working on Foil.

## Conventions

- **One requirements document.** Behavior changes start in
  requirements.md. Other documents describe design, plans, or how to
  contribute; they never add requirements.
- **One plan per release**, named `plan-vX.Y.Z.md`. A plan is the record of
  that release. Current behavior is requirements.md.
- **Every document in this folder is listed above.** A test checks this.
- **No design archives.** An issue note is removed once its decision is in
  requirements.md. Earlier drafts live in git history and at release tags.
