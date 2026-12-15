#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

[[ "$EUID" -eq 0 ]] || { echo "请使用 root 执行此脚本（例如 sudo bash deploy/install.sh）。" >&2; exit 1; }
[[ -f /etc/debian_version ]] || { echo "仅支持 Debian。" >&2; exit 1; }
command -v python3 >/dev/null || { echo "请先安装 Python 3。" >&2; exit 1; }
command -v openssl >/dev/null || { echo "请先安装 OpenSSL。" >&2; exit 1; }
command -v docker >/dev/null || { echo "请先安装 Docker Engine 和 Compose 插件。" >&2; exit 1; }
docker compose version >/dev/null || { echo "缺少 Docker Compose 插件。" >&2; exit 1; }

echo "检测到的 IPv4 地址："
ip -o -4 addr show scope global | awk '{print $2, $4}' || true
read -r -p "请输入绑定的内网 IPv4: " BIND_IP

export BIND_IP
python3 <<'PY'
import ipaddress, os, pathlib, secrets, urllib.parse
path = pathlib.Path(".env")
if not path.exists():
    path.write_text(pathlib.Path(".env.example").read_text())
values = {}
for line in path.read_text().splitlines():
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        values[k.strip()] = v.strip()

def fresh():
    return secrets.token_hex(32)

values["BIND_IP"] = str(ipaddress.IPv4Address(os.environ["BIND_IP"]))
values.setdefault("TZ", "Asia/Shanghai")
values.setdefault("POSTGRES_DB", "helpdesk")
values.setdefault("POSTGRES_USER", "helpdesk")
if not values.get("POSTGRES_PASSWORD") or values["POSTGRES_PASSWORD"].startswith("REPLACE_"):
    values["POSTGRES_PASSWORD"] = fresh()
if not values.get("APP_SECRET_KEY") or values["APP_SECRET_KEY"].startswith("REPLACE_"):
    values["APP_SECRET_KEY"] = fresh()
if not values.get("ADMIN_USERNAME") or values["ADMIN_USERNAME"].startswith("REPLACE_"):
    values["ADMIN_USERNAME"] = "admin"
generated_admin = False
if not values.get("ADMIN_PASSWORD") or values["ADMIN_PASSWORD"].startswith("REPLACE_"):
    values["ADMIN_PASSWORD"] = fresh()
    generated_admin = True
values.setdefault("TOKEN_EXPIRE_HOURS", "8")
if not values.get("REMOTE_CREDENTIAL_KEY") or values["REMOTE_CREDENTIAL_KEY"].startswith("REPLACE_"):
    values["REMOTE_CREDENTIAL_KEY"] = fresh()
password = urllib.parse.quote(values["POSTGRES_PASSWORD"], safe="")
values["DATABASE_URL"] = (
    "postgresql+psycopg://" + urllib.parse.quote(values["POSTGRES_USER"], safe="") +
    ":" + password + "@postgres:5432/" +
    urllib.parse.quote(values["POSTGRES_DB"], safe="")
)
path.write_text("\n".join(f"{k}={v}" for k, v in values.items()) + "\n")
path.chmod(0o600)
if generated_admin:
    cred = pathlib.Path("/root/it-helpdesk-admin-credentials.txt")
    cred.write_text("IT Helpdesk 管理员首次登录信息\n账号：" + values["ADMIN_USERNAME"] +
                    "\n密码：" + values["ADMIN_PASSWORD"] + "\n")
    cred.chmod(0o600)
    print("已生成管理员初始密码，保存在 /root/it-helpdesk-admin-credentials.txt（权限 600）。")
PY

if [[ -d storage/postgres ]] && find storage/postgres -mindepth 1 -maxdepth 1 -print -quit | grep -q .; then
  echo "检测到已有 PostgreSQL 数据目录。第二轮调整了工单表结构，当前尚未提供旧库自动迁移。为保护现有工单，安装已停止。请先备份数据库并完成迁移，或在确认无需保留旧数据后使用全新数据目录。" >&2
  exit 1
fi
mkdir -p storage/postgres
chmod 700 storage
docker compose config >/dev/null
docker compose up -d --build
docker compose ps
echo
echo "安装完成。访问 http://$BIND_IP/"
echo "首次生成的管理员密码请从 /root/it-helpdesk-admin-credentials.txt 读取。"
echo "当前为纯内网 HTTP 部署；请仅允许可信办公网访问，并了解 Windows 密码传输风险。"
