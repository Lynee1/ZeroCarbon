#!/usr/bin/env bash
# 在服务器上用 root 运行：bash setup_server.sh parkopt_package.zip
# 适用 Ubuntu 22.04。不会设置任何密码，登录密码由您最后手动设置。
set -euo pipefail
PKG="${1:?用法: bash setup_server.sh parkopt_package.zip}"
apt-get update
apt-get install -y python3-venv python3-pip nginx apache2-utils unzip
id parkopt >/dev/null 2>&1 || useradd --system --create-home --shell /usr/sbin/nologin parkopt
mkdir -p /opt/parkopt
unzip -o "$PKG" -d /opt/parkopt
cd /opt/parkopt
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt
mkdir -p data/runs data/snapshots
chown -R parkopt:parkopt /opt/parkopt
cp deploy/parkopt.service /etc/systemd/system/parkopt.service
cp deploy/nginx_parkopt.conf /etc/nginx/sites-available/parkopt
ln -sf /etc/nginx/sites-available/parkopt /etc/nginx/sites-enabled/parkopt
rm -f /etc/nginx/sites-enabled/default
systemctl daemon-reload
systemctl enable --now parkopt
if [ -f /etc/nginx/parkopt.htpasswd ]; then
  nginx -t && systemctl reload nginx
  echo "完成。已有登录文件，网站已更新。"
else
  echo "还差一步：先设置登录账号，再启动 nginx："
  echo "  htpasswd -c /etc/nginx/parkopt.htpasswd 您的用户名"
  echo "  nginx -t && systemctl restart nginx"
fi
