# IT Helpdesk

企业内网 IT 报修工单系统，第二轮实现员工报修、凭证查询和管理员工单处理闭环。

## 第二轮已实现

- 员工免注册提交工单，记录姓名、部门、联系方式、故障类别/描述、设备名称/IP/操作系统和紧急程度。
- 创建工单时生成工单编号和独立高熵查询凭证；凭证仅在提交成功时显示一次，数据库只保存 SHA-256 摘要。
- 员工通过工单编号 + 查询凭证查询状态和公开处理记录。
- 管理员通过环境变量配置的独立账号登录，使用限时 JWT Bearer Token。
- 管理员工单列表、状态筛选、关键字搜索、详情、状态更新、公开处理记录和内部备注。
- 状态变化与处理记录写入 ticket_events，内部备注不会向员工查询接口公开。
- 首次启动自动创建数据库表，健康检查验证 PostgreSQL 连接。

## 技术栈

Vue 3 + Vite + TypeScript + Element Plus；FastAPI + SQLAlchemy 2 + PostgreSQL；Docker Compose + Nginx。

## Debian 部署

推荐先以 root 执行自动安装脚本：`bash deploy/install.sh`。脚本会交互填写内网 IPv4，生成数据库密码、JWT 密钥和管理员初始密码，自动写入 `.env` 并启动 Compose。若脚本生成了管理员密码，请从 `/root/it-helpdesk-admin-credentials.txt` 读取并妥善保管。

也可手动部署：

1. 复制 .env.example 为 .env。
2. 编辑 .env，设置 BIND_IP、POSTGRES_PASSWORD、DATABASE_URL、APP_SECRET_KEY、ADMIN_USERNAME 和 ADMIN_PASSWORD。
3. DATABASE_URL 的用户名、密码、数据库名必须与 POSTGRES_* 配置一致；密码若含 URL 特殊字符，必须进行 URL 编码。
4. 启动：docker compose up -d --build
5. 检查：docker compose ps；docker compose logs -f backend
6. 浏览器访问 http://服务器内网IP/

可使用 openssl rand -hex 32 生成 APP_SECRET_KEY。管理员密码请设置为独立强密码，并将 .env 权限限制为仅管理员可读（chmod 600 .env）。

## API

- GET /api/v1/health
- POST /api/v1/tickets
- POST /api/v1/tickets/lookup
- POST /api/v1/admin/login
- GET /api/v1/admin/tickets
- GET /api/v1/admin/tickets/{id}
- PATCH /api/v1/admin/tickets/{id}
- POST /api/v1/admin/tickets/{id}/comments

Swagger 文档位于 /docs。

## 数据库升级说明

当前使用 SQLAlchemy create_all 创建缺失表，不会自动修改已有表结构。若第一轮数据库已经运行并保存了数据，不能依赖本次启动完成字段迁移。请先备份数据库并执行正式迁移；首次部署或空数据库可直接启动。后续应引入 Alembic。

## Windows 远程协助（内网 HTTP）

- 员工勾选远程协助授权后，需填写设备 IP、Windows 用户名及密码；密码由 AES-256-GCM 加密后保存，明文不进入工单详情、查询接口或日志。
- 首次安装脚本会生成 REMOTE_CREDENTIAL_KEY（32 字节十六进制）。该密钥必须单独备份，不能与数据库备份放在同一位置；丢失后无法解密已有凭据。
- 管理员受理工单后，可申请 90 秒有效的一次性启动令牌，由 Windows 辅助程序兑换凭据并启动 mstsc。管理员可手动删除服务器保存的密码；删除操作写入内部处理日志。
- HTTP 不提供传输机密性和服务端身份认证；应用层 AES 只保护数据库静态数据，不能防止局域网中间人攻击。只可在隔离、受控的内网使用，并限制网络访问。

## Windows 远程协助（内网 HTTP）

- 员工勾选远程协助授权后，需填写设备 IP、Windows 用户名及密码；密码由 AES-256-GCM 加密后保存，明文不会出现在工单详情、员工查询结果或处理日志中。
- 安装脚本会生成 `REMOTE_CREDENTIAL_KEY`（32 字节十六进制）。该密钥必须独立备份，不能与数据库备份放在同一位置；丢失后无法解密已有凭据。
- 管理员受理工单后，点击“启动远程桌面 mstsc”，网页申请 90 秒有效的一次性令牌，并调用 `ithelpdesk://` 协议启动 Windows 辅助程序。辅助程序兑换凭据、写入 Windows 当前会话的凭据管理器并启动 mstsc；mstsc 退出后清除该会话凭据。
- 管理员可在工单详情手动删除服务器保存的密码；删除操作写入内部处理日志。
- 首次使用前，在管理员 Windows 电脑上将 `windows-agent` 目录下载到本地，使用 PowerShell 执行 `Set-ExecutionPolicy -Scope Process Bypass`，再运行 `windows-agent/install.ps1`。需要 .NET Framework 4.8。卸载运行 `windows-agent/uninstall.ps1`。
- HTTP 不提供传输机密性和服务端身份认证；AES 只保护数据库静态数据，不能防止局域网中间人攻击。只可在隔离、受控的内网使用，并限制访问来源。

## 安全边界与未完成项

- 不收集验证码、恢复密钥或其他与远程维护无关的账号密钥。
- 查询凭证等同于工单访问密钥，员工需妥善保管。
- 当前管理员是单一环境变量账号，不支持多管理员、角色分权或密码修改。
- 当前 Nginx 使用 HTTP，纯内网部署不配置证书；请接受并管控 HTTP 传输风险。
- 尚未实现附件上传、邮件/消息通知、操作限流、审计导出、备份恢复自动化。
- Windows mstsc 辅助程序尚未完成集成；不得将 Windows RDP 3389 暴露到公网。
