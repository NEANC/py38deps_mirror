#!/bin/sh
# 仅在构建阶段安装 Alpine 签名包并创建非特权运行账户。
set -eu
apk add --no-cache ca-certificates curl lighttpd openrc python3 supercronic tzdata tini flock
addgroup -g 10001 mirror
adduser -D -H -h /var/lib/py38deps-mirror -u 10001 -G mirror mirror
mkdir -p /var/lib/py38deps-mirror
chown 10001:10001 /var/lib/py38deps-mirror
chmod 700 /var/lib/py38deps-mirror
chmod 755 /app/docker/*.sh /app/scripts/*.sh /app/scripts/openrc/*
