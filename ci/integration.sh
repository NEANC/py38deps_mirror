#!/bin/sh
# 仅使用本次测试新建的容器、镜像标签和命名卷，不发布宿主端口。
set -eu
image=${1:?请提供候选镜像 ID}
run=$(mktemp -d /tmp/py38test.XXXXXXXX)
suffix=$(basename "$run" | tr '[:upper:]' '[:lower:]')
volume="$suffix-data"
client="py38deps-client:$suffix"
root=/var/lib/py38deps-mirror
id=
created=no

# 按实际容器 ID 和随机资源名回收本轮资源。
cleanup() {
    if [ -n "$id" ]; then
        docker logs --tail 30 "$id" 2>&1 || true
        docker rm -f "$id" >/dev/null || true
    fi
    if [ "$created" = yes ]; then docker volume rm "$volume" >/dev/null || true; fi
    docker image rm "$client" >/dev/null 2>&1 || true
    rmdir "$run"
}
trap cleanup EXIT
trap 'exit 1' INT TERM
docker volume create --label "py38deps.test=$suffix" "$volume" >/dev/null
created=yes

# 所有阶段复用同一卷，按阶段选择隔离网络或公开上游。
start_mirror() {
    id=$(docker run -d --label "py38deps.test=$suffix" --read-only --cap-drop ALL \
        --security-opt no-new-privileges:true --mount "type=volume,src=$volume,dst=$root" \
        -e PACKAGES=hpack "$@" "$image")
    test "$(docker exec "$id" id -u)" = 10001
}

# 限时等待 HTTP 端点达到期望状态。
await_http() {
    counter=0
    while [ "$counter" -lt 120 ]; do
        status=$(docker exec "$id" curl -s --max-time 3 -o /dev/null -w '%{response_code}' \
            "http://127.0.0.1:8080/$1" || true)
        if [ "$status" = "$2" ]; then return 0; fi
        counter=$((counter + 1))
        sleep 1
    done
    echo "等待 $1 返回 $2 超时" >&2
    return 1
}

# 验证停止过程能正常结束，确保没有其他使用同一卷的实例。
stop_mirror() {
    docker stop -t 20 "$id" >/dev/null
    test "$(docker inspect -f '{{.State.ExitCode}}' "$id")" = 0
    docker rm "$id" >/dev/null
    id=
}

start_mirror --network none -e ENABLE_HOSTS_UPDATE=no -e ENABLE_CRON=no
await_http healthz 200
await_http readyz 503
await_http simple/ 503
stop_mirror
start_mirror
await_http readyz 200
docker exec "$id" rc-service --user mirror-http status
docker exec "$id" rc-service --user mirror-scheduler status
# 在独立测试卷中破坏一个文件，校验增量修复和对外路径约束。
docker exec "$id" sh -ec '
    file=$(find "$HOME/public/packages" -name "hpack*.whl" | head -n 1)
    test -n "$file"
    printf corrupted > "$file"
    mkdir -p "$HOME/public/packages/abcd"
    printf invalid > "$HOME/public/packages/abcd/test.whl"
    test "$(curl -s -o /dev/null -w "%{response_code}" http://127.0.0.1:8080/packages/abcd/test.whl)" = 404
    python3 -m scripts.mirror_sync sync
    test "$(sha256sum "$file" | cut -d" " -f1)" = "$(basename "$(dirname "$file")")"
'
docker exec "$id" sh -ec 'test -s "$HOME/current"; test -s "$HOME/runtime/crontab"'
docker restart -t 20 "$id" >/dev/null
await_http simple/hpack/ 200
stop_mirror
start_mirror --network none -e ENABLE_HOSTS_UPDATE=no -e ENABLE_CRON=no
await_http readyz 200
docker exec "$id" sh -ec '
    index="$HOME/public/snapshots/$(cat "$HOME/current")/index.html"
    mv "$index" "$HOME/tmp/hidden"
    test "$(curl -s -o /dev/null -w "%{response_code}" http://127.0.0.1:8080/readyz)" = 503
    mv "$HOME/tmp/hidden" "$index"
'
await_http readyz 200
docker build -q -f tests/client.Dockerfile -t "$client" tests
docker run --rm --network container:"$id" --cap-drop ALL --security-opt no-new-privileges:true "$client"
stop_mirror
echo '容器离线恢复和反代客户端验收通过'
