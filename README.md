<h1 align="center">
  <a href="https://atomsdemo.bigdoggy.cn/home">
    <img src="docs/images/atomsdemo-logo.webp" width="440" alt="AtomsDemo">
  </a>
</h1>

<p align="center">
  一个模仿 Atoms 工作台的多 Agent 网站开发 Demo。<br>
  用自然语言描述你的想法，Agent 团队就能协作构建网站，你可以实时预览、继续修改，并一键发布到自己的子域名。
</p>

<p align="center">
  <a href="https://github.com/BigDoggle/atoms-demo/actions/workflows/delivery.yml?query=branch%3Amain"><img alt="main 分支 CI/CD 状态" src="https://img.shields.io/github/actions/workflow/status/BigDoggle/atoms-demo/delivery.yml?branch=main&amp;label=CI%2FCD"></a>
  <a href="docs/Agent运行配置.md"><img alt="Pi 团队包含 8 个 Agent 角色" src="https://img.shields.io/badge/Pi-8%20Agents-8064bb"></a>
  <a href="docs/Agent运行配置.md"><img alt="模型服务使用 DeepSeek" src="https://img.shields.io/badge/Model-DeepSeek-406bd4"></a>
</p>

<p align="center">
  <strong><a href="https://atomsdemo.bigdoggy.cn/home">在线体验</a></strong> ·
  <a href="#快速开始">快速开始</a> ·
  <a href="docs/工作台设计.md">工作台设计</a>
</p>

从首页发送第一条需求即可新建项目。例如「做一个阅读打卡网页，能记录今天读了多少页。」看到预览后，继续告诉团队你想改哪里。

![桌面工作台左侧展示团队分工和验收回复，右侧是交互计数器的 V3 预览](docs/images/workbench.png)

## 项目亮点

**团队协作**　负责人自动派工和验收，你也可以用 `@` 点名成员。每个角色保留自己的会话，接手任务时可以查阅项目里的讨论和交付记录。

**任务验收**　Agent 在隔离环境中构建作品，用真实浏览器验证交互。下面这次交付中，V5 因手机上找不到「确认添加」按钮被退回。修正后，V6 通过了桌面和手机检查，两次结果都保存在同一张任务卡里。

![任务卡中的手机检查证据、退回原因和修正后的 V6 验收记录](docs/images/task-evidence.png)

**编辑与发布**　你可以直接编辑源码、恢复历史版本，或从某一版克隆新项目。访客始终看到最近一次确认发布的版本。在手机上打开概览，也能查看线上版本、修改域名前缀或将作品下线。

<img src="docs/images/mobile-overview.png" width="280" alt="手机工作台显示应用在线、已发布 V2 和已连接的作品域名">

## 技术栈

| 模块 | 实现 |
| --- | --- |
| 工作台 | React、TypeScript、Vite，使用 CodeMirror 编辑源码 |
| Agent 团队 | Pi 运行各角色会话，DeepSeek 提供模型推理，Exa 提供联网搜索 |
| 服务与同步 | FastAPI、SQLite，使用 SSE 同步对话、任务和版本状态 |
| 构建与验收 | esbuild、Vite 构建 React 作品，Playwright 驱动 Chromium 执行页面检查 |
| 部署 | GitHub Actions 构建并测试镜像，推送到 GHCR 后通过 SSH 部署到阿里云 ECS，Caddy 提供 HTTPS |

## 快速开始

本地运行完整工作台需要 Docker 和 Compose V2。先克隆仓库。

```sh
git clone https://github.com/BigDoggle/atoms-demo.git
cd atoms-demo
```

将 `.env.example` 复制为 `.env`，填入 `DEEPSEEK_API_KEY` 以启用 Agent。首次启动时运行以下命令。

```sh
docker compose up -d --build
```

打开[本地工作台](http://localhost:18080/home)。日常使用 `docker compose stop` 停止服务，下次执行 `docker compose start` 即可复用已有容器。

## 深入阅读

- [本地意图评测](docs/本地意图评测.md) · 12 条多轮场景、真实浏览器取证和独立 LLM 评分
- [工作台设计](https://github.com/BigDoggle/atoms-demo/blob/main/docs/工作台设计.md) · 交互流程、Agent 协作和版本管理
- [Agent 运行配置](https://github.com/BigDoggle/atoms-demo/blob/main/docs/Agent运行配置.md) · 角色提示词、记忆、工具权限和模型配置
- [CI/CD 工作流](https://github.com/BigDoggle/atoms-demo/actions/workflows/delivery.yml) · 构建、测试和生产部署记录
