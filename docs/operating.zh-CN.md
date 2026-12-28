# 运筹操作指南

本指南是 [README](../README.md) 背后的详细手册，涵盖搭建、第一支舰队、日常操作、恢复、webhook、升级和桥。[演示](demo.zh-CN.md) 是一次从 `foil init` 到修复被合并的脚本化运行；[架构](architecture.md) 说明组件和数据流；[需求](requirements.md) 仍是规范来源。

## 第一支舰队之前

你需要 Python 3.11+、Git、tmux 3.2+，以及至少一个已在本机登录、受支持的 Agent CLI：Claude Code、Codex、Antigravity、OpenCode 或 Grok。运筹从不经手这次登录。每个席位都无界面地运行它的 CLI，每一轮一个进程，所以没有席位会停在对话框上：需要人才能继续的一轮会结束，席位报告它需要什么。先手动把每个 harness 运行一次，接受它的更新、首次运行和意见征集对话框；你的 Agent 会请你这样做，并把这些留给你。

内置预设在对每个 CLI 实际跑过之前，都标为未验证。[live-runs.md](live-runs.md) 记录每个 harness 和场景的最新结果。全局预设在 `init` 之前就算数。其他 CLI 用 `<root>/harnesses.toml` 或 `<root>/harnesses/<id>.toml` 里的一个小预设文件接入。

## 角色与模型

每个角色是一个模板，里面是一份有序的 harness 列表，每一项是一个 id、可选的模型和可选的推理强度，写作 `id/model#effort`。该角色每启动一次就取下一项，所以换掉的主座也会轮到下一项。同一个 harness 上的其余各项是席位的备用模型：席位的模型连续两轮失败时（比如套餐用完或上游不稳定），这一轮改用下一个模型，会话不变；30 分钟后席位再试回自己的模型。主座可以用长上下文的小模型做统筹，架构师和需求分析师用推理最强的模型，实现者和验证者可以用快速的模型，审查者可以来自另一家厂商；训练不同，盲区也不同，这又多了一层独立性。

席位可以在目标进行中换模型：`foil seat model NAME MODEL` 会把那个席位（包括主座）换到同一个 CLI 的另一个模型上，会话不变，从它的下一轮开始生效。角色列表和舰队覆盖设置不会被改写。每个席位各自使用自己 CLI 的登录，工作因此分摊到你已经付费的多个订阅上。运筹从不保存密钥或登录信息。某个模型额度用完，而同一个 CLI 还能用另一个模型时，先换模型再运行 `foil seat resume`；要换 harness，先写交接，再运行 `foil seat renew NAME --harness ID/MODEL`。

任务文件 `board/tasks/<id>.md` 是任务说明，邮件是指向它的指针。`foil seat spawn --task` 写成那封邮件，并不写任务文件。你只和自己的 Agent 对话，它是你的操作员。每个目标的主座负责管理，操作员把主座的问题带给你。

每个舰队从一开始就能为整个周期配齐人手：`foil init` 会把 `researcher`、`requirements-analyst`、`architect`、`ux-designer`、`verifier` 和 `role-designer` 与 `lead`、`implementer`、`reviewer` 一起写进全局名册，而且不能移除。其中两个负责软件团队在动手构建之前的工作。`requirements-analyst` 把目标变成可以用测试检查的需求、范围和待定问题；`ux-designer` 设计用户要走的每条流程、流程中的每个状态，以及用户看到的确切文字。目标会改变人们的使用方式时，主座在探索阶段把任务交给它们。小修复用不上它们，没人使用的角色也不花任何成本。

工作需要一个名册里没有的角色时，比如设备操作员或侦察员，让主座把需求交给 `role-designer`。它通过主座问你几个偏好问题，从最接近的现有角色出发，到外部的角色定义库里找这个角色（你指定的库，或者许可允许复用的公开合集），只改写合用的部分而不照搬，记下来源和许可，然后交回一份人设草稿：一项工作、它的语气、它不能做的事，以及它只用到的工具。让审查者设法挑出草稿的问题。你批准后把它写到 `<root>/personas/<role>.md`，再运行 `foil roster add <role>`。设计者从不自己加角色，主座只在你要求时才加。

## 把目标交给你的 Agent

人要做的只有一句话。在仓库里，把它交给你已经在用的编程 Agent：

```text
Install Foil from https://github.com/TiantianFlow/foil, onboard this repository with it, and start a fleet. My goal: <goal>.
```

Agent 随后会：

- 把 `foil` 设为在沙箱外、不经提示运行，并让自己的文件工具只能写这个舰队的看板目录，存储里的其他目录都不行。这是一次性设置，由你批准。`tmux` 不这样放行，也没有哪一步需要它：没有什么会往席位里打字。`foil mail wait --wake` 只运行全局或内置预设里的命令。启动席位时仍会运行项目目录里 harness 文件指定的命令；那个文件在看板目录之外，技能文件也要求 Agent 不要写它。然后安装运筹并运行 `foil init`。如果命令打印 `foil: no harness installed`，它什么都没写；先安装上面的某个 CLI，再运行一次 `foil init`。
- 读报告，运行 `foil roster list`，并请你把每个 harness id 运行一次，接受它的更新、首次运行和意见征集对话框，或者请你确认已经完成。它用 `foil roster` 设置每个模板的 harness 列表和 `permission`。共用清单是 `<root>/harnesses.toml`、`<root>/roles.toml` 和 `<root>/mapping.toml`。`init` 不写项目里的 `roles.toml`、`mapping.toml` 或 `harnesses.toml`，并且删掉这些路径。`init` 为每个角色写入一条映射，并且 `permission = "auto"`。每个舰队共用这三份清单。`FOIL_FLEET` 选择舰队，默认是 `main`。`roster update ROLE harness=ID/MODEL,ID/MODEL` 一次设置角色的整个列表，`model` 只改只有一项的列表。在舰队里，两者都改写该舰队的 `overrides.toml`，下一次启动会带上它。角色每启动一次就取下一项，列表改过之后从第一项重新开始。只把主座改成 `auto` 不会让工人席位无人值守；[限制](#限制) 说明 `auto` 仍会带来什么。
- 提议为名册用到的每个 harness 安装 pstack 方法（一套以 MIT 许可发布、用于严谨开发的技能），你同意后只安装缺少的部分。主座在任务说明里点名一个方法，比如对抗式审查或先写测试的修复，席位照着做。
- 先提交或收起自己手上未完成的改动，因为工人席位从 `HEAD` 开分支。
- 用你的原话把目标交给一个主座：`foil seat spawn lead --task "..."`。从这时起它是操作员：它不规划、不配人、不实现，也不评判这个目标。这些由主座在自己的目标分支上完成。
- 用 `foil mail wait` 接收舰队的消息，harness 允许时放在后台运行，并读 `board/status.md` 里主座的问题。它把每个问题带给你，再用 `foil send lead` 发回你的回答。
- 目标的 `status.md` 写着 `state: done` 并且你同意后，用 `foil fleet merge` 合并。

加入主座是可选的。你要求时，Agent 运行 `foil seat join lead`，暂时成为主座；这时每个舰队事件都落在它自己的对话里，消耗它的 token。你想把握的那个决定做完后，它写好 `board/handoffs/lead.md`，运行 `foil seat leave`，再启动一个主座接着做。

没有拿到那句话就启动的 Agent，改用 `init` 打印的指针：

```text
Read <path to the packaged operator skill>, then start a fleet. My goal: <goal>.
```

运筹本身不会在你的 harness 里安装任何东西；唯一的安装是可选的 pstack 方法，由你的 Agent 在你同意后运行。指针指向已安装包里的操作员技能，加入时才会写出主座的指令文件。

## 手动操作

同样的步骤，自己来敲。先安装运筹，再在仓库里：

```sh
uv tool install --upgrade foil-ai
cd your-repo
foil init
foil roster list
```

读报告，用 `foil roster` 设置默认模板。运筹在 tmux 里启动主座。如果项目目录里已经有 `board/status.md`，先记下它的 `updated` 值，供下一个目标使用。然后带着目标启动主座：

```sh
foil seat spawn lead --task "the goal"
foil mail wait
foil seat list
foil seat peek lead
```

主座的第一条提示已经带上了它的指令，所以消息里只放目标或回答。主座给你发邮件时，`foil mail wait` 就会返回，但那封邮件仍算新的，直到 `foil mail wait --timeout 0` 再打印一次并把它记为已看。项目目录里的 `board/status.md` 是主座自己的报告，也会列出要问你的问题；用 `foil send lead "..."` 回答。`foil inbox` 按固定顺序列出需要你处理的事，`foil brief` 打印每个舰队的目标、状态、总览状态、标题、当前进展、下一步、最近的日志、未答问题和卡住的项。两者只读文件，不调用模型。状态里有一份清单，写明已经完成的和还剩下的。如果这个文件本来就在，只有 `updated` 变了，目标才算完成。

结束时先用 `foil fleet merge` 合并，因为主座被停掉后，合并的不再是它后来所在的目标分支。然后 `foil seat kill --all` 会停掉每个席位，分支和 worktree 都会保留。被停掉的席位名字会一直保留，直到 `foil seat archive NAME`。这条命令释放名字，不删除 worktree、分支、邮箱或未提交的工作。`foil seat list --archived` 显示保存的 worktree 路径。留下的席位工作树在 `<project folder>/worktrees/<label>`。干净的用 `git worktree remove <path>` 删掉。不干净的需要 `--force`，那会丢掉未提交的工作。

## 同时进行几个目标

每个目标是同一个检出目录上的一个舰队，用 `FOIL_FLEET` 命名。从舰队外启动的主座在一个新的目标分支 `foil/goal-<fleet>` 上工作，它的工人从这个分支开分支。你的 Agent 作为操作员，可以同时看管几个这样的主座，或者一个加入的主座加上旁边几个启动的主座：

```sh
FOIL_FLEET=docs foil seat spawn lead --task "the goal for the docs fleet"
foil mail wait --all-fleets
foil seat list --all-fleets
FOIL_FLEET=docs foil send lead "the answer"
```

`--all-fleets` 打印的每一行都以它的舰队开头。那个舰队的 `status.md` 写着 `state: done` 时，用 `foil fleet merge` 合并目标分支。工作区不干净、两个舰队改了同一个文件、或内容冲突时，命令只拒绝一次，检出保持原样。

## 从外部查看

没人在对话里时，要查看各个舰队，可以定时运行 `foil mail wait --all-fleets --timeout 0`。它打印新到的内容、标为已读，然后退出；没有新内容时打印 `no new mail`。间隔按工作所处的阶段来定。每五到十分钟一次，只用于舰队正在执行你推动的变更时，而且最多几个小时。工作在等一件耗时的事，比如观察期、采集基线或一次很长的测试时，改成每小时一次，再放宽到每隔几小时或每天一次；五到十分钟一次的定时不要连续跑超过一天。给定时写明结束条件，比如那个舰队的 `status.md` 写着 `state: done`，条件满足后就删掉它。例如每小时一次的 crontab 行，`REPO` 是检出目录，`YOUR_PATH` 是你的 `PATH`，`HOME_DIR` 是你的主目录：

```sh
0 * * * * cd REPO && PATH=YOUR_PATH foil mail wait --all-fleets --timeout 0 >> HOME_DIR/foil-inbox.log 2>&1
```

回来时读那个日志，或者交给你的 Agent。Agent 自己安排的定时查看也按同样的规则，操作员技能（[../skills/operator.md](../skills/operator.md)）里写明了。

要看一个舰队的工作进行得怎样，在 Foil 检出目录里运行 `python3 scripts/board_audit.py BOARD`，`BOARD` 是这个舰队的看板目录，也就是放 `status.md` 的那个。它只读任务、结果和状态文件的 front matter，打印各种结果的数量、每个角色的通过率、失败三次以上的 subject、同一个 subject 和同一个角色上最长的连续失败，未答复的问题，还有第一轮就通过的 subject 占比、每个 subject 第一次通过前失败了几轮，以及你发给席位的消息数和每个通过的 subject 平均几条。这些是放开更多自动合并之前需要的数字；回滚发生在 git 里，看板上数不到。只有主座在任务里写了 `subject`，才会按 subject 计数。改过技能或人设之后再跑一次，对比前后的数字。每隔几周，把脚本的输出和它读过的看板交给角色设计者，请它复盘：哪些角色有重叠，哪种失败出现了两次，哪些应该合并、收窄、退役或变成一项检查。它只提建议，由你决定。

## 如果什么都没发生

运行 `foil seat list`。状态一列说明席位是 `working`（一轮正在运行）、`idle`（在等邮件）、`paused` 还是 `dead`；第六列是它的会话 id。然后对那个席位运行 `foil seat peek`：窗格里，每一轮的输出夹在 `foil: turn started` 和 `foil: turn ended` 两行之间。失败的一轮先在同一个模型上重试一次。如果角色列表里同一个 CLI 还有别的模型，连续第二次失败会把这一轮移到那个模型上，第五列会标上 `(fallback)`，直到席位回到自己的模型。剩下的最后一个模型会在 30 秒、2 分钟和 8 分钟后重试；之后席位变成 `paused`，运筹把原因发邮件给主座（或你）。修好原因，比如过期的登录（手动运行一次那个 CLI），再运行 `foil seat resume NAME`。如果是某个模型的额度用完了，而同一个 CLI 还能用另一个模型，先运行 `foil seat model NAME MODEL` 再恢复，会话就在那个模型上继续。死掉的席位会变成一封来自 `foil`、写明席位名字的邮件，`foil seat resume` 在同一个会话上重启它。

## Webhook

当你启动一个舰队，并且一个 webhook 可以叫醒你时，用 `foil fleet target set URL` 把目标设成你自己的唤醒地址。`foil fleet target secret` 打开签名，并且只打印路径。默认头是 `Foil-Signature`，可选参数可以改掉它。发出去的是 completion、failure、decision 和 fleet-done。普通日志事件，包括 `turn_end`、`retry` 和 `leave`，只留在磁盘上，不发送。载荷里没有日志，也没有凭据。发送失败的记录留在 `foil inbox`。`attempted` 成为 true 之后，核心不再 POST 那条记录。重放是你自己 POST 存下来的载荷。没有自动重试。

## 在两个目标之间更新

顺序是先停掉、再升级、最后运行 `foil init`。要从 0.4 升到 0.5.4，不要恢复 0.4 启动的席位。`foil init` 会在 `fleets/main/` 里还没有对应目录、或目录是空的时候，把项目根上的 `board/` 和 `run/` 移进去。它不读取 `templates/<role>.toml`。`init` 把每个还没有的默认角色写进 `<root>/roles.toml`，并在 `<root>/mapping.toml` 里为每个还没有的角色写一行映射。它不写项目里的 `roles.toml`、`mapping.toml` 或 `harnesses.toml`，并且删掉这些路径。新写的清单是 `permission = "auto"`，并且不写 `model`。`memory/` 里的教训和席位工作树都留着。`FOIL_FLEET` 默认是 `main`。

目标合并后运行 `foil seat kill --all`；如果你的 Agent 加入了主座，再运行 `foil seat leave`。接着再运行一次安装命令，然后在每个项目里运行 `foil init`，再启动下一个舰队。还留着 0.3.x 仓库内 `.foil/` 的项目，要在运行安装命令之前用那个旧的 `foil` 停掉。tmux 窗口已经不在的过期席位同样算在内。如果 `PATH` 上已经没有那个旧的 `foil`，就在旁边安装 0.3.4，这不会替换当前的 `foil`：`UV_TOOL_DIR=DIR UV_TOOL_BIN_DIR=DIR/bin uv tool install "git+https://github.com/TiantianFlow/foil.git@v0.3.4"`，然后运行 `DIR/bin/foil seat kill --all`。用 pipx 则是：`PIPX_HOME=DIR PIPX_BIN_DIR=DIR/bin pipx install "git+https://github.com/TiantianFlow/foil.git@v0.3.4"`，然后运行 `DIR/bin/foil seat kill --all`。那些席位还在时不要运行 `foil init`，也不要把那个目录挪走。

上一个目标留在报告打印的项目目录里的 `board/status.md` 已经写着 `state: done`，所以下一个目标开始前先记下它的 `updated` 行，等它变化。`foil seat kill --all` 之后两种情况都可能出现，所以要运行 `tmux ls`。如果列出了任何会话，预设里点名的 `env` 变量来自该服务器，启动前用 `tmux set-environment -g NAME VALUE` 设置。如果它说没有服务器在运行，下一次启动会从你的 shell 拉起服务器。

## 席位和看板如何工作

- **你只和自己的私人 Agent，也就是操作员对话。** 这个 Agent 就是界面：它用 `foil seat spawn lead` 带着你的目标启动主座，由主座据此写下任务；这个 Agent 自己再通过 webhook 事件听舰队回话。`foil fleet target` 把这些事件指到一个由事件触发的例程。你不坐在舰队的对话里。主座卡住了，或者有个选择需要拍板，它就沿着同一个 Agent 回来，由这个 Agent 来问你。运筹不启动这个私人 Agent，也不往它里面打字。
- **主座为一个目标做决定。** 它带着目标走完开发周期：把每个决定讲清楚，把每份工作交给一个席位，按证据在结果之间做选择，并在目标分支上整合。它自己不写设计、代码或调研。目标依次经过探索、决定、实现、挑战与整合；小任务直接进入实现。`foil seat spawn lead` 在 tmux 里启动主座。它通过邮件和房间听其他席位回话，并把决定或卡住的状态发回给那个私人 Agent。
- **实现者和审查者无界面运行。** Agent CLI 跑在 tmux 窗口里，一轮一个进程，启动时带上它的角色说明。启动的主座总会得到目标 worktree 和分支；其他席位只有在模板设置了 `worktree` 时才有自己的 worktree 和分支，默认的实现者模板就是这样。每个席位都从干净的上下文开始，只看到自己的角色和任务；审查者从没看过实现者的思路，只看结果，所以它检查的是工作本身，而不是那套说法。
- **看板是普通文件。** 邮件、房间帖子、笔记和 `status.md` 都在 `foil init` 打印的项目目录里。那个目录在仓库之外。席位用 `foil mail` 读邮件，用 `foil board` 读其他看板文件，包括房间帖子。
- **消息都是文件。** `foil send` 为一位收件人写一封邮件文件。`foil post` 为该房间的成员和它点名 `@name` 的席位写一个房间文件；最后在那里写的是 decline 的成员除外。主座开房间、改成员、关房间；工人只回复。席位收到邮件或帖子时，它的运行器启动下一轮，那一轮的提示列出新文件。`foil fleet pause` 阻止该舰队的所有运行器启动新一轮，包括新席位的第一轮，并把邮件排到 `foil fleet resume`。已经在跑的一轮会跑完。
- **启动的主座和加入的主座是两条入口。** 运筹在 tmux 里启动的主座用 `foil send user` 回你，你用 `foil mail list` 或 `foil mail wait` 读。加入的主座就是你自己的 Agent 会话；`foil seat join lead` 让它成为主座，不用另开对话；这时每个舰队事件都消耗那个会话的 token，所以只在你想亲自把握时加入，之后离开。两种情况下都不会往窗口里打字。
- **主领和桥在舰队之上。** `foil master start` 为这台机器启动一个主领，管理所有舰队。你和主座都用 `foil send master` 给它写信。它只提议；不合并、不杀死、不归档。它没有自己的守护进程，也从不解读席位屏幕上的内容。桥就是下面介绍的网页。
- **会话和文件会留存。** 邮件、任务、状态和教训都是普通文件，工作成果落在普通的 Git 分支上。它们经得住 tmux 会话被杀或机器重启，`foil seat resume` 会把席位重新拉起来。上下文快满或到了里程碑的席位，写一份交接，`foil seat renew` 用新会话接着做，名字、工作树和分支都不变。关掉终端，舰队照样工作；用 tmux 重新连上即可。Linux 或 macOS 都可以，本机或通过 SSH 连到远程机器也都行。

## 桥预览

桥是一个可选的独立软件包，不在 PyPI 上发布，要从本仓库的 `addons/bridge` 子目录安装。它在 `127.0.0.1` 上提供一个本地页面。首页一行一个目标：等你、停了没人动、看不清、在推进、等别人或已结束，原因写在行下。很长的问题先显示短句，打开后才看到全文。对话、回答和舰队控制仍在这个页面上。除自动化浏览器测试之外，它还没有经过实际使用验证。

## 限制

运筹保护的是遵守说明的席位，不是把恶意进程隔离开。席位身份来自运筹启动它时设置的环境变量 `FOIL_SEAT_ID`。没有哪个参数能让一个席位自称是另一个席位。在这台机器上你能做的事，以你的身份运行的进程也能做。

每个席位的 git 会先运行运筹的 `pre-commit` 和 `pre-push` 钩子，再运行你仓库自己的钩子；这些钩子只设在该席位的环境里。它们拒绝席位在自己工作树之外提交，拒绝推送以你的 git 邮箱（noreply 地址除外）作为作者的提交，也拒绝新增你的主目录路径、这台机器的主机名、这个邮箱或令牌的提交和推送。席位也不能推送或删除标签，不能删除远端已有的分支或其他引用，不能做镜像推送，不能改写已经推送的历史。只想由你自己改的路径，比如发布流程或许可证，可以写进项目目录里的 `protected.txt`，每行一个模式；以 `/` 结尾的一行覆盖整个文件夹。席位的提交或推送碰到这些路径就会被拒绝。检查只是尽力而为，席位也可以用 `--no-verify` 跳过。请检查席位推送的内容。提交署名打开时，已启动席位在本项目仓库里的提交还会带上 `Co-authored-by: Foil <177855728+TiantianFlow@users.noreply.github.com>`。要关掉这一点，在存储根目录的 `attribution.json` 里设置 `"stop": true`。

模板默认是 `permission = "auto"`。省略 `permission` 时，席位无人值守地运行。把 `permission` 设为 `permission = "ask"` 不加任何参数：无界面的一轮会拒绝任何需要审批的操作，席位报告它需要什么。把 `permission` 设成 `auto` 会插入该预设的自动批准参数。对 Claude，这些参数是 `--permission-mode` 和 `auto`。对 Codex，`auto` 是 `--dangerously-bypass-approvals-and-sandbox`，它同时关掉 Codex 自己的沙箱。Claude Code 的 auto 模式仍可能拒绝某些命令。那个席位仍然是你。

运筹从不解读席位屏幕上的内容，也不解读一轮的输出。`foil seat peek` 打印 tmux 原样捕获的文本。`foil seat list` 报告席位的状态，依据是它的窗口还在不在，以及它的运行器自己记录的：一轮是否正在运行、上一轮怎样结束（你自己的 Agent 则是 `joined`）。运行器只从一轮的输出里读一样东西：对自己生成会话 id 的 Antigravity、Codex 和 OpenCode，读第一轮 JSON 行里的 id。Agent 是否卡住、是否做完，由它们自己写在看板文件里。运筹不抓取窗格，也不往窗格里打字。

席位的每一轮都没有人来回答它。harness 若在一轮中途需要人（登录、更新、`ask` 下的审批），那一轮就结束或失败；运筹会重试失败的一轮；同一个模型连续失败两轮后，改用角色列表里同一 harness 上的下一个模型；最后一个模型重试三次仍失败时，暂停席位并发邮件说明原因。运行超过角色 `turn_timeout`（默认四小时）的一轮会被结束，运筹发邮件告诉读者它被停掉了。会话还不存在时，运筹按失败的一轮处理：照样重试并改用备用模型，然后暂停席位。会话已经存在时，这一轮的事项记为已送达，席位继续等下一封邮件。一轮进行中到达的邮件，等下一轮再交给它。

## 进一步了解

- [demo.zh-CN.md](demo.zh-CN.md) 和 [demo.md](demo.md) — 一次真实运行，从 `foil init` 到修复被合并
- [architecture.md](architecture.md) — 组件、数据流和模块边界
- [mcp.md](mcp.md) — 在本机或另一台机器接入 MCP 客户端，并用 webhook 唤醒它
- [mcp-client.md](mcp-client.md) — 客户端技能：以人的身份对主领说话，但不要充当主领
- [../skills/operator.md](../skills/operator.md)、[../skills/joined.md](../skills/joined.md)、[../skills/lead.md](../skills/lead.md)、[../skills/worker.md](../skills/worker.md)、[../skills/master.md](../skills/master.md) — 每个角色运行哪些命令
- [live-runs.md](live-runs.md) — 每个 harness CLI 最新的真实运行结果
- [requirements.md](requirements.md) — 运筹必须做什么的规范说明
- [README.md](README.md) — 文档索引
- [../README.md](../README.md) — 简短的项目概览
- [../CONTRIBUTING.md](../CONTRIBUTING.md) — 搭建与检查
- [../CHANGELOG.md](../CHANGELOG.md) — 版本历史

如果运筹帮你省了时间，在 GitHub 上点一个 Star 能帮更多人找到它。完成目标后，你的 Agent 可能会提几次，之后很少再提；你说不用，它就不再提。
