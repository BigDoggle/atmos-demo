# Atmos 共享工作台

[打开公网工作台](https://atmos.47-238-236-186.sslip.io) · [单独打开预览](https://preview.47-238-236-186.sslip.io)

一个面向多 Agent 网站开发的共享工作台。初始化版本提供跨设备项目留言、SQLite 持久化、SSE 同步、独立来源的 Vite 示例预览，以及内网 Pi 运行时。留言会保存到项目时间线。团队派工、生成源码、代码编辑器和版本验收属于后续实现，详见[工作台设计](docs/工作台设计.md)。

## 本地启动

安装 Docker Compose V2，在仓库根目录运行：

```sh
docker compose up -d --build
docker compose ps
```

打开[本地工作台](http://localhost:18080)，预览可在[独立来源](http://localhost:18081)打开。在两个浏览器窗口发送一条留言可以验证同步，重启服务后消息仍在。普通 `docker compose down` 保留持久卷。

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

PR 会构建三个服务，并在临时 SQLite 数据库上验证双端消息同步、重启恢复及独立预览。推送 `main` 还会将通过测试的镜像推送到 GHCR，再通过 SSH 通知香港 ECS 拉取本次构建的三个镜像摘要。可在 [Actions](https://github.com/BigDoggle/atmos-demo/actions/workflows/delivery.yml) 查看每次发布，也可以手动重跑当前 `main`。

服务器串行切换版本，跳过已被新提交取代的任务。发布会检查正式 SQLite、Pi、独立预览和 HTTPS 返回的提交号。若切换后检查失败，会用之前记录的 Compose 配置和镜像恢复服务。SQLite、Pi 数据和证书使用原有命名卷；镜像回退不回滚业务数据。查询当前线上提交可访问 [健康接口](https://atmos.47-238-236-186.sslip.io/api/health) 的 `revision`。

生产环境设置位于 GitHub 的 `production` Environment，部署分支为 `main`。专用密钥保存在 `ATMOS_DEPLOY_KEY`，`SSH_HOST`、`SSH_KNOWN_HOSTS` 和 `WORKBENCH_ORIGIN` 是环境变量。SSH 主机公钥通过已认证的 Workbench 通道核对。ECS 上的 `atmos-deploy` 用户只能调用项目发布入口；拉取镜像使用当次作业的只读令牌。DeepSeek 密钥由服务器的 `/opt/atmos-demo/.env` 提供。

首次接入时，管理员在可信检出的根目录运行 `bash deploy/setup-ssh.sh < 部署公钥.pub`。修改主机发布脚本后也通过管理通道重新安装。生产版本记录保存在 `/var/lib/atmos-demo/deploy/`。日常检查可以在 Workbench 中运行 `cd /opt/atmos-demo && docker compose ps`。

## 连通性验证

工作台的 `/api/health` 读取 SQLite，`/api/runtime` 查询 Pi 模型目录。后者中的 `key_configured` 仅表示环境中已配置密钥。验证真实模型时，先在部署环境设置 `DEEPSEEK_API_KEY`，再运行：

```sh
docker compose up -d agent
docker compose exec -T agent npm run smoke
```

探针在临时目录生成随机值，要求 `deepseek-flash` 调用 Pi 的只读工具找回它。可向探针额外传入容器内的 PNG 路径和六位预期值，验证模型识别预览截图。模型探针只通过容器内命令执行。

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
