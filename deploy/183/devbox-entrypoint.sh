#!/usr/bin/env bash
# Devbox entrypoint: start sshd (key-only) + gunicorn --reload as dev (uid 1000).
set -e

DEV_GROUP="$(id -gn dev)"

mkdir -p /run/sshd /run/ssh_host_keys /home/dev/.ssh
if [ ! -f /run/ssh_host_keys/ssh_host_ed25519_key ]; then
    ssh-keygen -q -t ed25519 -N "" -f /run/ssh_host_keys/ssh_host_ed25519_key
fi
if [ ! -f /run/ssh_host_keys/ssh_host_rsa_key ]; then
    ssh-keygen -q -t rsa -b 3072 -N "" -f /run/ssh_host_keys/ssh_host_rsa_key
fi
touch /home/dev/.ssh/authorized_keys
chown -R dev:"$DEV_GROUP" /run/ssh_host_keys /home/dev/.ssh
chmod 700 /home/dev/.ssh
chmod 600 /home/dev/.ssh/authorized_keys /run/ssh_host_keys/*_key
chmod 644 /run/ssh_host_keys/*.pub

# Bind-mounted source & data belong to host ubuntu (uid 1000) == container dev.
# Also fixes any root-created SQLite -wal/-shm left by the pre-CMD entrypoint.
chown -R dev:"$DEV_GROUP" /data/instance /data/uploads 2>/dev/null || true
chown -R dev:"$DEV_GROUP" /app/.git /app/src /app/static/js 2>/dev/null || true

su -s /bin/bash dev -c 'git config --global --add safe.directory /app' 2>/dev/null || true
git config --global --add safe.directory /app 2>/dev/null || true

/usr/sbin/sshd -t -f /usr/local/etc/devbox_sshd_config
/usr/sbin/sshd -f /usr/local/etc/devbox_sshd_config -E /var/log/sshd.log
echo "devbox sshd started on port 22 (public key only, user: dev)"

cd /app
exec runuser -u dev -- env HOME=/home/dev USER=dev LOGNAME=dev SHELL=/bin/bash \
    PATH=/usr/local/bin:/usr/bin:/bin PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    gunicorn --reload --workers 1 --worker-class gthread --threads 8 \
    --bind 0.0.0.0:8899 --timeout 600 --no-control-socket src.app:app
