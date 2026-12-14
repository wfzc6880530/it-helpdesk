#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
[[ -f /etc/debian_version ]] || { echo "仅支持 Debian。" >&2; exit 1; }
echo "检测到的 IPv4 地址："
ip -o -4 addr show scope global | awk '{print $2, $4}' || true
read -r -p "请输入绑定的内网 IPv4: " BIND_IP
python3 - "$BIND_IP" <<'PY'
import ipaddress, pathlib, re, sys
ip = str(ipaddress.IPv4Address(sys.argv[1]))
p = pathlib.Path('.env')
if not p.exists(): p.write_text(pathlib.Path('.env.example').read_text())
s = p.read_text()
s = re.sub(r'(?m)^BIND_IP=.*$', f'BIND_IP={ip}', s)
p.write_text(s)
PY
mkdir -p storage/postgres
chmod 700 storage
command -v docker >/dev/null || { echo "请先安装 Docker Engine 和 Compose 插件。"; exit 1; }
docker compose version >/dev/null || { echo "缺少 Docker Compose 插件。"; exit 1; }
echo "请编辑 .env，设置强随机数据库密码和 APP_SECRET_KEY。"
read -r -p "完成后输入 yes 启动: " OK
[[ "$OK" == yes ]] || exit 1
docker compose config >/dev/null
docker compose up -d --build
docker compose ps
