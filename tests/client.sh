#!/bin/sh
# 与断网镜像共享回环接口，验证所有响应均来自本地服务。
set -eu
nginx -e stderr -t -c /test/nginx.conf
nginx -e stderr -c /test/nginx.conf
trap 'nginx -e stderr -c /test/nginx.conf -s quit' EXIT

# 检查 HTTP 状态码及静态文件的部分内容响应。
expect_status() {
    actual=$(curl --max-time 10 -sS -o /dev/null -w '%{response_code}' "$2")
    if [ "$actual" != "$1" ]; then
        echo "$2 期望 $1，实际 $actual" >&2
        exit 1
    fi
}

# 验证独立域名和子路径的相对链接、客户端安装与目录隔离。
check_endpoint() {
    base=$1
    for path in '' healthz readyz simple/ simple/hpack/ flat/; do
        expect_status 200 "$base/$path"
    done
    for path in config/mirror.env current runtime/crontab hosts/snapshot.json tmp/flat.html \
        packages/ snapshots/ simple/missing/; do
        expect_status 404 "$base/$path"
    done
    curl -fsS "$base/simple/hpack/" > /tmp/listing
    if grep -q 'github.com' /tmp/listing; then exit 1; fi
    path=$(sed -n 's/.*href="..\/..\/\(packages\/[^#]*\)#sha256=.*/\1/p' /tmp/listing | head -n1)
    test -n "$path"
    curl -fsSI "$base/$path" | grep -qi 'accept-ranges: bytes'
    test "$(curl -fsS -o /tmp/part -w '%{response_code}' -r 0-15 "$base/$path")" = 206
    test "$(wc -c </tmp/part)" -eq 16
    curl -fsS -C - -o /tmp/part "$base/$path"
    test "$(sha256sum /tmp/part | cut -d' ' -f1)" = "$(echo "$path" | cut -d/ -f2)"
    python3 -m pip --isolated --disable-pip-version-check download --no-deps --no-cache-dir \
        --index-url "$base/simple/" --dest "$2/pip" hpack
    uv --no-cache --no-config pip install --no-deps --target "$2/uv" \
        --index-url "$base/simple/" --python /usr/bin/python3 hpack
    test -f "$2/uv/hpack/__init__.py"
    python3 -m pip --isolated --disable-pip-version-check download --no-deps --no-cache-dir \
        --no-index --find-links "$base/flat/" --dest "$2/flat" hpack
    echo "反代验收通过 $base"
}

check_endpoint http://127.0.0.1:18080 /tmp/root
check_endpoint http://127.0.0.1:18080/py38deps /tmp/sub
