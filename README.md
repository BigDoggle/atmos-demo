# Atmos 共享工作台

[打开公网工作台](https://atomsdemo.bigdoggy.cn) · [单独打开预览](https://preview.47-238-236-186.sslip.io)

一个面向多 Agent 网站开发的共享工作台。带有 Agent 的开发版支持 Mike 派工、直接点名成员和 Alex 工程师模式。角色通过 Pi 调用 DeepSeek，主动查询共享记录，各自保留可重开的 JSONL 会话。Alex 可以生成、追改多文件 React 作品，构建版本并用独立 Chromium 操作作品。工作台显示实际的交付、验收结论和截图。完整范围见[工作台设计](docs/工作台设计.md)。

## 本地启动

安装 Docker Compose V2，在仓库根目录运行：

```sh
docker compose up -d --build
docker compose ps
```

打开[本地工作台](http://localhost:18080)，预览可在[独立来源](http://localhost:18081)打开。要执行 Agent 任务，请通过当前环境或本机 `.env` 提供 `DEEPSEEK_API_KEY`。输入制作网页的需求即可开始。在输入框左下角的加号菜单中可切换团队模式。执行中提交的新消息进入共享队列，正常结束后队首自动发出。失败或中断时可在输入框上方继续或结束这轮。普通 `docker compose down` 保留数据库、产物与角色记忆。

### Agent 的执行链路

八个角色默认启用 DeepSeek 的 `low` 思考强度，并可通过 Pi 的 MCP 客户端使用 Exa 搜索公开网页。工作流程保留实际来源链接。可在项目概览查看当前启用的成员，在部署环境按角色调整权限。[思考与联网搜索配置](docs/Agent运行配置.md#调整思考和搜索权限)

FastAPI 将用户需求和轮次一起写入 SQLite，Pi 工作进程领取租约。团队模式默认交给 Mike，点名消息交给对应角色，工程师模式直接交给 Alex。每个角色可以按条目 ID 查询自己的原始记忆，或按作者、关键词、消息 ID 查询公开记录。聊天左侧按角色展示实际步骤和工具状态，整轮成功后显示一次最终答复。多端通过 SSE 同步工作流程、验收和队列。完整提示词、工具权限与运行组件见 [Agent 运行配置](docs/Agent运行配置.md)。

Alex 提交的一批源码变更形成一个版本。隔离容器用虚拟文件系统解析 TSX 和 CSS，再由固定配置的 Vite 打包 React 框架。构建失败时工作台显示当前源码版和最近可运行的预览版。Chromium 打开该版本的同一组产物，按角色指定的动作点击、输入、刷新或核对文字，保存操作结果与截图。首次生成须有桌面和手机视口证据才能通过验收。

### 项目与对话

从侧栏打开「首页」发送第一条消息，即可创建一个项目。点「项目」查看作品卡片、收藏或重新进入；复制工作台链接可让另一台设备进入同一段对话。原工作台及其历史沿用原地址。项目各自保存 SQLite 数据、Pi 角色记忆和编辑草稿；新的作品预览使用独立子域名，隔离浏览器存储。云端使用同一条泛域名解析。

### 共享队列与中断续做

运行中输入框右下角显示停止按钮，回车或点击「加入队列」可排入下一条消息。队列有内容时才出现，也可选择「立即发送」引导当前执行。

任务执行中，回车会把消息放入共享队列。可以编辑、删除、拖动排序，手机也有上下移动按钮。「立即发送」将指令送入当前轮，Agent 在当前步骤及工具结束后处理。「回复此问题」把答案交给提出问题的成员。暂停队列后正在进行的任务继续；停止执行则同时暂停后续出队。中断后选择「继续这轮」可重开原角色会话，接续已有任务、版本和交付。

在本地有模型的联调环境运行 `checks/lifecycle_ui.py <地址> --stack <Compose 项目名> --chrome <浏览器路径>`，用桌面和手机视口验证队列并重启该 API。对版本联调样例运行 `checks/lifecycle_handoff.py <地址> --stack <Compose 项目名>`，在派工和交付后分别中断、恢复，并核对实际写入的版本与验收结论。CI 的 `checks/lifecycle_contract.py` 在临时 SQLite 库重放网络重试、迟到引导以及退回返工。

### 共享编辑与版本历史

在电脑或手机的「代码」面板编辑文件，停笔约 650 毫秒后自动保存一版并触发构建，切换文件时立即发起保存。两端改动不同位置时自动合并；同一位置出现冲突时保留输入供选择。构建失败可在源码面板定位，预览继续显示当前分支上最近的成功产物。

从聊天顶部的时钟或项目菜单打开「历史记录」。点卡片会打开当时的作品，并把对话平滑滚动到交付位置。点卡片上的「克隆」可修改项目名称，在共享工作区新建独立对话。选中版本的源码和已有构建产物成为新项目的 V1，原项目的聊天、任务和试玩链接留在原处。点「恢复」并确认后，各设备才会同步切换项目源码。聊天和旧版本继续保留，下一次编辑产生新的编号，父版本指向刚恢复的版本。端到端复验使用 `python checks/version_ui.py <独立本地工作台地址> --chrome <Chrome 路径>`，会在该项目创建和恢复版本；人工与 Alex 的并发写入、重试和旧库升级由 `checks/version_contract.py` 在临时数据库验证。

在同一联调项目配置模型后，可用 `checks/version_dialogue.py` 验证跨版本续聊。测试先请 Alex 讨论两个候选文案，恢复较早的源码，然后只告诉它“按上一轮的第二条改”。脚本比对实际提交的全部文件、父版本和最终验收记录。

三个发布镜像运行四个容器。构建与浏览器检查容器 `sandbox` 和 `agent` 使用同一镜像摘要，前者关闭网络、使用只读根文件系统、限制内存和 CPU，仅通过 Unix socket 接收作品与检查请求。它不挂载 SQLite、角色记忆或模型密钥。桌面与手机检查依次使用 Chromium。

可在空的独立测试项目中用 `python checks/agent_flow.py <工作台地址> --chrome <浏览器路径>` 执行真实模型验收。它会发出一条团队需求并排队一条工程师追改，在两个浏览器上下文核对作品与截图，产生模型调用费用。CI 通过 `checks/agent_contract.py` 和 `checks/preview_sandbox.mjs` 覆盖队列幂等、失效租约、真实构建及双视口操作，使用离线测试源码。

用 `python checks/agent_dialogue.py <独立空工作台地址> --chrome <浏览器路径>` 可从真实输入框验证同角色续聊、换角色后承接或开启独立话题、点名专家协作以及回答语言。原始答复和公开工具事件保存在 `artifacts/agent-dialogue/real-replies.json`。

## 公网部署

在 Ubuntu 主机安装 Docker 与 Compose V2，把仓库克隆到独立目录。将两个域名的 DNS 指向该主机，并开放 TCP 80 和 443。复制 `.env.example` 为 `.env`，分别填写工作台和预览的站点名与 HTTPS 来源。保护配置文件后执行：

```sh
chmod 600 .env
docker compose --parallel 1 build
docker compose up -d
docker compose ps
```

Caddy 在公网模式申请并续期证书。API、SQLite 与 Agent 运行时仅通过 Compose 内网通信，公开预览只提供静态资源。

### GitHub Actions 自动发布

PR 会构建三个镜像，并在临时 SQLite 数据库上验证双端消息同步、重启恢复及独立预览。推送 `main` 还会将通过测试的镜像推送到 GHCR，再通过 SSH 通知香港 ECS 拉取本次构建的三个镜像摘要。可在 [Actions](https://github.com/BigDoggle/atmos-demo/actions/workflows/delivery.yml) 查看每次发布，也可以手动重跑当前 `main`。

服务器串行切换版本，跳过已被新提交取代的任务。发布会检查正式 SQLite、Pi、独立预览和 HTTPS 返回的提交号。若切换后检查失败，会用之前记录的 Compose 配置和镜像恢复服务。SQLite、Pi 数据和证书使用原有命名卷；镜像回退不回滚业务数据。查询当前线上提交可访问 [健康接口](https://atomsdemo.bigdoggy.cn/api/health) 的 `revision`。

生产环境设置位于 GitHub 的 `production` Environment，部署分支为 `main`。专用密钥保存在 `ATMOS_DEPLOY_KEY`，`SSH_HOST`、`SSH_KNOWN_HOSTS` 和 `WORKBENCH_ORIGIN` 是环境变量。SSH 主机公钥通过已认证的 Workbench 通道核对。ECS 上的 `atmos-deploy` 用户只能调用项目发布入口；拉取镜像使用当次作业的只读令牌。DeepSeek 密钥由服务器的 `/opt/atmos-demo/.env` 提供。

首次接入时，管理员在可信检出的根目录运行 `bash deploy/setup-ssh.sh < 部署公钥.pub`。修改主机发布脚本后也通过管理通道重新安装。生产版本记录保存在 `/var/lib/atmos-demo/deploy/`。日常检查可以在 Workbench 中运行 `cd /opt/atmos-demo && docker compose ps`。

## 连通性验证

工作台的 `/api/health` 读取 SQLite，`/api/runtime` 查询 Pi 模型目录。后者中的 `key_configured` 仅表示环境中已配置密钥。验证真实模型时，先在部署环境设置 `DEEPSEEK_API_KEY`，再运行：

```sh
docker compose up -d agent
docker compose exec -T agent npm run smoke
```

探针在临时目录生成随机值，要求 `deepseek-flash` 调用 Pi 的只读工具找回它。可向探针额外传入容器内的 PNG 路径和六位预期值，验证模型识别预览截图。模型探针只通过容器内命令执行。

### 固定版本试玩

在工作台点「发布」，选择构建成功的版本并填写子域名前缀。例如 `diary` 对应 `https://diary.atomsdemo.bigdoggy.cn`。新建代码版本或恢复历史版本后，访客仍然打开已发布的版本。点右上角「更新」可将同一地址切换到另一个版本。

「概览」展示应用状态、线上版本和已连接的域名。域名行可以打开作品、复制链接或修改前缀；改名时可以让旧地址跳转，最多保留最近两次启用的跳转。关闭跳转的旧前缀仍由原作品保留。应用下线会同时关闭所有访问入口，重新上线后恢复各域名原有的启停设置。也可从「管理域名」单独停用一个地址。桌面和手机共享这些设置。

生产 DNS 将 `*.atomsdemo.bigdoggy.cn` 作为 CNAME 指向工作台域名。Caddy 按需为已经登记的作品域名申请证书，首次连接可能等待签发。试玩域名只提供入口、脚本和样式，三者均按 SQLite 中的链接状态与版本读取。本地 Compose 使用 `http://<前缀>.localhost:18081`。

### 初始化验收记录

2026 年 12 月 4 日，在阿里云香港 ECS 上构建并启动了这套服务。两个 HTTPS 地址使用随实例公网 IP 解析的临时域名。

| 检查 | 实际结果 |
| --- | --- |
| 公网入口 | 外部 Chrome 打开工作台，收到 SSE 连接状态，并在嵌入预览中将计数从 00 增加到 01。预览域名请求工作台 API 返回 404。 |
| 跨端同步 | 两个独立 Chromium 会话分别使用桌面和手机视口。桌面提交后，手机视口收到同一条记录，重放该请求仍返回原消息 ID。 |
| 数据恢复 | ECS 单独重启 API 容器，SQLite 中原有的项目记录仍可读取。 |
| Pi 和模型 | Pi 调用只读工具取得随机文件内容。浏览器在独立预览中生成标记 `650684` 并截图，随后 DeepSeek 从该 PNG 回答正确。 |

浏览器证据和模型联调结果保存在 ECS 的 `/var/lib/atmos-demo/evidence/bootstrap/`。手机视口验收使用 Chromium 模拟，真机蜂窝网络和多 Agent 并发负载留到产品联调阶段。

要复验浏览器链路，可在测试环境安装 Python 的 `playwright==1.58.0` 和对应的 Chromium，再运行以下命令。`--write-message` 会新增一条共享留言，可省略以执行只读预览检查。

```sh
python checks/browser.py http://localhost:18080 --write-message "双端同步测试"
```
