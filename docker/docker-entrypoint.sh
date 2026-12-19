#!/bin/sh
# 使用卷锁隔离实例，用 OpenRC 用户会话管理常驻服务。
set -eu
umask 077
cd /app
exec 9>"$HOME/instance.lock"
flock -n 9 || { echo '此卷已有运行实例' >&2; exit 75; }
python3 -m scripts.runtime
for service in mirror-http mirror-scheduler; do
    ln -sf "/app/scripts/openrc/$service" "$XDG_CONFIG_HOME/rc/init.d/$service"
done
sh /usr/libexec/rc/sh/openrc-user.sh start

# 先停调度和写入，再停只读服务。
stop_services() {
    trap - EXIT TERM INT
    for name in mirror-scheduler mirror-http; do
        rc-service --user "$name" stop || true
    done
}
trap stop_services EXIT
trap 'exit 0' TERM INT
for service in mirror-http mirror-scheduler; do
    rc-service --user "$service" zap >/dev/null 2>&1 || true
    rm -f "$XDG_RUNTIME_DIR/$service.pid"
    rc-service --user "$service" start
done
while :; do
    sleep 5 &
    wait $!
    for service in mirror-http mirror-scheduler; do
        rc-service --user "$service" status >/dev/null || exit 1
    done
done
