# Atmos 共享工作台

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

Caddy 在公网模式申请并续期证书。API、SQLite 与 Agent 运行时仅通过 Compose 内网通信，公开预览只提供静态资源。升级可在同一目录签出目标提交，重新构建并启动，各命名卷保留原数据。

## 连通性验证

工作台的 `/api/health` 读取 SQLite，`/api/runtime` 查询 Pi 模型目录。后者中的 `key_configured` 仅表示环境中已配置密钥。验证真实模型时，先在部署环境设置 `DEEPSEEK_API_KEY`，再运行：

```sh
docker compose up -d agent
docker compose exec -T agent npm run smoke
```

探针在临时目录生成随机值，要求 `deepseek-flash` 调用 Pi 的只读工具找回它。可向探针额外传入容器内的 PNG 路径和六位预期值，验证模型识别预览截图。模型探针只通过容器内命令执行。
