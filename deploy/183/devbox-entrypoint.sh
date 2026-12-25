#!/usr/bin/env bash
# Devbox entrypoint (runs as root only to fix ownership & launch daemons):
# - chowns bind-mounted dirs to dev (uid 1000 == host ubuntu)
# - runs DB init & admin check AS dev (same owner for /tmp migration lock)
# - starts sshd (key-only, background)
# - execs gunicorn --reload AS dev in foreground (PID 1)
set -e

DEV_GROUP="$(id -gn dev)"
as_dev() {
    runuser -u dev -- env HOME=/home/dev USER=dev LOGNAME=dev SHELL=/bin/bash \
        PATH=/usr/local/bin:/usr/bin:/bin PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 "$@"
}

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

# Clean stale root-owned migration locks and align data/source ownership.
rm -f /tmp/speakr_migration_*.lock
chown -R dev:"$DEV_GROUP" /data/instance /data/uploads 2>/dev/null || true
chown -R dev:"$DEV_GROUP" /app/.git 2>/dev/null || true

as_dev git config --global --add safe.directory /app || true

cd /app
mkdir -p /data/uploads /data/instance
if [ ! -f /data/instance/transcriptions.db ]; then
    echo "Database doesn't exist. Creating new database..."
    as_dev python -c "from src.app import app, db; app.app_context().push(); db.create_all()"
else
    echo "Database exists. Checking for schema updates..."
    as_dev python -c "from src.app import app; app.app_context().push()"
fi

if [ -n "$ADMIN_USERNAME" ] && [ -n "$ADMIN_EMAIL" ] && { [ -n "$ADMIN_PASSWORD" ] || [ -n "$ADMIN_PASSWORD_FILE" ]; }; then
    as_dev python scripts/docker_create_admin.py
fi

/usr/sbin/sshd -t -f /usr/local/etc/devbox_sshd_config
/usr/sbin/sshd -f /usr/local/etc/devbox_sshd_config -E /var/log/sshd.log
echo "devbox sshd started on port 22 (public key only, user: dev)"

exec runuser -u dev -- env HOME=/home/dev USER=dev LOGNAME=dev SHELL=/bin/bash \
    PATH=/usr/local/bin:/usr/bin:/bin PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    gunicorn --reload --workers 1 --worker-class gthread --threads 8 \
    --bind 0.0.0.0:8899 --timeout 600 --no-control-socket src.app:app
