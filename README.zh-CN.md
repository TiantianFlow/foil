# 运筹 · Foil
[Apache-2.0](LICENSE) · [PyPI](https://pypi.org/project/foil-ai/) · [English](https://github.com/TiantianFlow/foil/blob/main/README.md)

**你的 Agent 们的忠诚反对派。**

运筹是一个开源命令行工具，在 tmux 中为开发者运行一支编程 Agent 团队；开发者可以在同一个 Git 仓库里让多个 Agent 工作，同时始终只和已经在用的 Agent 对话。它会把一个失败的测试变成实现者修复、全新审查者检查补丁。

截至 2026 年 12 月 14 日，运筹在 GitHub 上共有 [21 个 Release](https://github.com/TiantianFlow/foil/releases)，最新版本 v0.7.5 于 2026 年 12 月 13 日（UTC）发布。

[演示](https://github.com/TiantianFlow/foil/blob/main/docs/demo.zh-CN.md)会走完这样一次运行：你让 Agent 修好“测试期待加法、代码却做减法”的问题。它启动主座；主座把修复交给工人，审查者检查分支，最后由主座合并。需要你拍板的决定会沿着同一个 Agent 回来。

每个目标都按软件团队的阶段推进：席位先探明事实、需求和可选方案；审查者先攻击提议的设计，主座再做选择；实现者照着设计构建；合并前再由审查者设法击破整个结果。小而明确的修复直接进入构建。你同意后，Agent 会安装 pstack 方法，主座就能要求席位使用某个具名方法，比如对抗式审查或先写测试的修复。主座在每一步都依据席位给出的证据做决定，自己不写代码。这个循环的目标是收敛。同一项工作失败两轮后，主座不再发出同一类的第三次修复：它让一个席位去检验这些修复共同的假设，或者消除整类失败，或者来问你。审查者只因改动造成的问题拦下它，比如没满足的需求、用户会碰到的缺陷或失败的检查；不因个人口味拦下，也不因基线本来就有的问题拦下，除非改动照搬了它或新触及了它。定时任务先检查自己的工具、登录和输入，并说明缺什么；同样的失败出现两次就停下，等你说怎么修。

## 一个人、一个 Agent、一支舰队

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://github.com/TiantianFlow/foil/raw/main/docs/images/cycle-dark.png">
  <img alt="Foil 的开发循环：你的个人 Agent 为每个目标启动主座；主座把每个任务交给 Foil 附带的角色（安装 pstack 后附上方法），依次经过探索、决定、构建和挑战；合并前先通过检查；舰队通过 webhook 回报你的 Agent，由你批准合并。" src="https://github.com/TiantianFlow/foil/raw/main/docs/images/cycle-light.png">
</picture>

你继续和自己常用的 Agent 对话，比如 Grok Bot。它为每个目标启动一个主座；主座把每个任务交给一个角色，角色来自 Foil 附带的循环角色，或由角色设计者为你起草的新角色；你同意安装 pstack 后，还会附上它的一个方法。舰队通过 webhook 回报你的 Agent，你点头之前什么都不会合并。

套餐用完或上游不稳定，不会让目标停下来。给角色在同一个 CLI 上配一个备用模型，席位的模型连续两轮失败时，就在同一个会话里改用备用模型继续，30 分钟后再试回自己的模型。

## 开始使用

你需要 Python 3.11+、Git、tmux 3.2+，以及一个已登录、受支持的 Agent CLI。在仓库里把这句话交给你的 Agent：
```text
Install Foil from https://github.com/TiantianFlow/foil, onboard this repository with it, and start a fleet. My goal: <goal>.
```
它会安装运筹并启动主座 `lead`。`foil init` 会在 `mapping.toml` 的默认映射和 `roles.toml` 的角色模板里写好能覆盖整个循环的名册：`implementer`、`reviewer`、`researcher`、`requirements-analyst`、`architect`、`ux-designer`、`verifier` 和 `role-designer`。先自己把每个 CLI 运行一次，接受更新、首次运行和意见征集提示；它把这些留给你。只把主座设成 `auto` 不会让工人席位无人值守，所以无人值守前请先读[限制](#限制)。

你的 Agent 始终是你的操作员：它为每个目标启动一个主座，把主座的问题带给你，你同意后再合并；目标由主座推进，具体工作由席位完成。你想亲自把握某个决定时，Agent 可以暂时加入主座，但这时每个舰队事件都消耗它自己的 token，所以加入是可选的，那个决定做完它就离开。
### 手动操作

运行 `uv tool install --upgrade foil-ai`、`foil init` 和 `foil roster list`。如果已经有 `board/status.md`，先记下它的 `updated` 值，再运行 `foil seat spawn lead --task "the goal"` 和 `foil mail wait`。
### 如果什么都没发生

运行 `foil seat list`；[恢复指南](https://github.com/TiantianFlow/foil/blob/main/docs/operating.zh-CN.md#如果什么都没发生)说明 `peek`、重试、登录、额度和 resume。
## 从外部查看
间隔按工作所处的阶段来定。只有正在推进的几小时内才频繁检查，不要连续跑超过一天；工作进入长时间等待后就放宽，并给定时写明结束条件。条件满足后就删掉它。例如，替换占位符后定时运行这一行：
`0 * * * * cd REPO && PATH=YOUR_PATH foil mail wait --all-fleets --timeout 0 >> HOME_DIR/foil-inbox.log 2>&1`
要看一个舰队的循环在哪里白白多跑了轮次，比如哪项工作反复失败、哪个角色很少通过，在 Foil 检出目录里运行 `python3 scripts/board_audit.py BOARD`，改过角色后再跑一次对比。打包好的 `role-designer` 可以据此提出角色调整，或在工作需要时起草新角色；[操作指南](https://github.com/TiantianFlow/foil/blob/main/docs/operating.zh-CN.md#从外部查看)两者都有说明。
## 限制
运筹保护的是遵守说明的席位，不是把恶意进程隔离开。席位以你的权限运行；省略 permission 时无人值守，auto 可能关掉该 harness 自己的沙箱。Git 钩子对私有文本和工作树边界的检查只是尽力而为。
运筹从不解读、抓取或往席位屏幕里打字；只有需要会话 id 的预设才从输出里读取会话 id。
## 进一步了解
[操作指南](https://github.com/TiantianFlow/foil/blob/main/docs/operating.zh-CN.md) · [架构](https://github.com/TiantianFlow/foil/blob/main/docs/architecture.md) · [MCP](https://github.com/TiantianFlow/foil/blob/main/docs/mcp.md) · [文档索引](https://github.com/TiantianFlow/foil/blob/main/docs/README.md)
[贡献指南](https://github.com/TiantianFlow/foil/blob/main/CONTRIBUTING.md) · [变更日志](https://github.com/TiantianFlow/foil/blob/main/CHANGELOG.md)

如果运筹帮你省了时间，在 GitHub 上[点一个 Star](https://github.com/TiantianFlow/foil) 能帮更多人找到它。我们只请求这一点。

已启动的席位会在提交里加上 `Co-authored-by: Foil <177855728+TiantianFlow@users.noreply.github.com>`。要关掉这一点，在运筹的存储根目录（`$FOIL_HOME`，否则 `$XDG_DATA_HOME/foil`，否则 `~/.local/share/foil`）的 `attribution.json` 里设置 `"stop": true`。
