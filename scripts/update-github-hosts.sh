#!/bin/sh
# 将地址刷新作为可独立调用的运维命令。
set -eu
cd /app
exec python3 -m scripts.mirror_sync hosts
