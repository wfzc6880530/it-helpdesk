# IT Helpdesk

企业内网 IT 报修与设备管理平台（第一阶段开发骨架）。

## 当前版本

本仓库从 V1.0 基础业务系统开始：员工免注册提交报修、凭查询凭证查看工单、管理员登录和工单处理。设备 Agent、MeshCentral 浏览器远程桌面将在后续阶段接入。

## 技术栈

- Frontend: Vue 3 + Vite + TypeScript
- Backend: FastAPI + SQLAlchemy 2 + PostgreSQL
- Deployment: Docker Compose + Nginx
- Remote support: planned MeshCentral integration (not enabled in this initial scaffold)

## 开发状态

当前提交提供基础目录、健康检查 API、前端入口、数据库连接配置、Nginx 和 Compose 起点。尚未达到生产可用状态；上线前必须补齐认证、迁移、权限、限流、附件安全、TLS 和自动化测试。

## 快速开始（开发环境）

1. 复制 `.env.example` 为 `.env`，设置强随机密码和密钥。
2. 设置 `BIND_IP` 为服务器内网 IPv4 地址；若只在本机测试可使用 `127.0.0.1`。
3. 执行 `docker compose up -d --build`。
4. 检查 `docker compose ps` 和 `docker compose logs -f backend`。

默认入口使用 HTTP，仅供隔离的开发/测试环境。生产部署必须配置企业内网 HTTPS 证书和 DNS。

## 目录

- `backend/`: FastAPI 服务
- `frontend/`: Vue 前端
- `deploy/nginx/`: 反向代理配置
- `deploy/`: Debian 部署辅助脚本
- `storage/`: 运行时持久化目录（不提交 Git）

## 安全边界

- 员工报修查询必须使用高熵随机凭证；工单编号不是访问凭证。
- 不收集或保存 Windows 登录密码。
- 远程桌面不在本版本启用；后续必须单独实现设备绑定、员工授权、管理员 RBAC 和审计。
- 不要将数据库端口暴露到办公网或公网。
