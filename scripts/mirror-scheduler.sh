#!/bin/sh
# 在 OpenRC 的独立进程组内启动首次同步和定时调度。
set -eu
cd /app
root=/var/lib/py38deps-mirror
read -r TZ < "$root/runtime/timezone"
export TZ
export PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
child=
cron=

# 收到停止信号时回收启动任务和调度器。
stop_scheduler() {
    trap - TERM INT
    for pid in "$child" "$cron"; do
        if [ -n "$pid" ]; then kill -TERM "$pid" 2>/dev/null || true; fi
    done
    wait || true
    exit 0
}
trap stop_scheduler TERM INT

# 首次发布前持续退避重试，已有索引保持可读。
initial_sync() {
    /app/scripts/update-github-hosts.sh || echo '地址刷新失败，继续同步' >&2
    until python3 -m scripts.mirror_sync sync; do
        if [ -s "$root/current" ]; then return 0; fi
        echo '首次同步失败，60 秒后重试' >&2
        sleep 60
    done
    return 0
}

initial_sync &
child=$!
if [ -s "$root/runtime/crontab" ]; then
    supercronic -quiet -passthrough-logs "$root/runtime/crontab" &
    cron=$!
    wait "$cron"
    exit 1
fi
wait "$child"
child=
exec sleep infinity
