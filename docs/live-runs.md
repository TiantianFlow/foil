# Live runs

The live tier writes this table: the latest result of each scenario for each
harness CLI it ran against, with that CLI's version. CONTRIBUTING.md says
how to run the tier. A row is a run on one machine, not a promise about
another version of that CLI.

**Historical results.** The [November 29, 2026 snapshot](https://github.com/TiantianFlow/foil/blob/25dfa9ce20c6dbba0d66b416abc63cb5fc80a731/docs/live-runs.md) recorded 19 failures in 33 rows while Foil reported 0.7.0. [PR #174](https://github.com/TiantianFlow/foil/pull/174) explains one failure. Codex completed both turns in one session, but the exporter rejected the recording. The other failures have no confirmed cause in that record. Only six of the snapshot’s 14 passes waited for agent work (scenarios 4a, 4b and 5 on Codex and Grok). The snapshot predates 0.7.5, which shipped [new instruction delivery for Grok and OpenCode](https://github.com/TiantianFlow/foil/pull/238) and [per-role reasoning effort](https://github.com/TiantianFlow/foil/pull/240) without testing either change in a live turn.

| Harness | CLI version | Scenario | Result | Date | Foil |
|---|---|---|---|---|---|
| agy | 1.5.20 | preset_round_trip | failed | 2026-11-29 | 0.7.0 |
| claude | 2.1.306 (Claude Code) | 1 | failed | 2026-11-29 | 0.7.0 |
| claude | 2.1.306 (Claude Code) | 2 | passed | 2026-11-29 | 0.7.0 |
| claude | 2.1.306 (Claude Code) | 3 | failed | 2026-11-29 | 0.7.0 |
| claude | 2.1.306 (Claude Code) | 5 | failed | 2026-11-29 | 0.7.0 |
| claude | 2.1.306 (Claude Code) | 6 | passed | 2026-11-29 | 0.7.0 |
| claude | 2.1.306 (Claude Code) | preset_round_trip | failed | 2026-11-29 | 0.7.0 |
| claude | 2.1.306 (Claude Code) | scenario_4a | failed | 2026-11-29 | 0.7.0 |
| claude | 2.1.306 (Claude Code) | scenario_4b | failed | 2026-11-29 | 0.7.0 |
| codex | codex-cli 0.167.0 | 1 | failed | 2026-11-29 | 0.7.0 |
| codex | codex-cli 0.167.0 | 2 | passed | 2026-11-29 | 0.7.0 |
| codex | codex-cli 0.167.0 | 3 | failed | 2026-11-29 | 0.7.0 |
| codex | codex-cli 0.167.0 | 5 | passed | 2026-11-29 | 0.7.0 |
| codex | codex-cli 0.167.0 | 6 | passed | 2026-11-29 | 0.7.0 |
| codex | codex-cli 0.167.0 | preset_round_trip | failed | 2026-11-29 | 0.7.0 |
| codex | codex-cli 0.167.0 | scenario_4a | passed | 2026-11-29 | 0.7.0 |
| codex | codex-cli 0.167.0 | scenario_4b | passed | 2026-11-29 | 0.7.0 |
| grok | grok 1.0.5 (5115b46bc909) [stable] | 1 | failed | 2026-11-29 | 0.7.0 |
| grok | grok 1.0.5 (5115b46bc909) [stable] | 2 | passed | 2026-11-29 | 0.7.0 |
| grok | grok 1.0.5 (5115b46bc909) [stable] | 3 | failed | 2026-11-29 | 0.7.0 |
| grok | grok 1.0.5 (5115b46bc909) [stable] | 5 | passed | 2026-11-29 | 0.7.0 |
| grok | grok 1.0.5 (5115b46bc909) [stable] | 6 | passed | 2026-11-29 | 0.7.0 |
| grok | grok 1.0.5 (5115b46bc909) [stable] | preset_round_trip | failed | 2026-11-29 | 0.7.0 |
| grok | grok 1.0.5 (5115b46bc909) [stable] | scenario_4a | passed | 2026-11-29 | 0.7.0 |
| grok | grok 1.0.5 (5115b46bc909) [stable] | scenario_4b | passed | 2026-11-29 | 0.7.0 |
| opencode | 1.19.0 | 1 | failed | 2026-11-29 | 0.7.0 |
| opencode | 1.19.0 | 2 | passed | 2026-11-29 | 0.7.0 |
| opencode | 1.19.0 | 3 | failed | 2026-11-29 | 0.7.0 |
| opencode | 1.19.0 | 5 | failed | 2026-11-29 | 0.7.0 |
| opencode | 1.19.0 | 6 | passed | 2026-11-29 | 0.7.0 |
| opencode | 1.19.0 | preset_round_trip | failed | 2026-11-29 | 0.7.0 |
| opencode | 1.19.0 | scenario_4a | failed | 2026-11-29 | 0.7.0 |
| opencode | 1.19.0 | scenario_4b | failed | 2026-11-29 | 0.7.0 |

fake is the packaged double, not a login CLI, and this probe does not run it.
