# py38deps_mirror

将 [py38deps](https://github.com/py38deps/py38deps) 的全部或指定项目同步到本机，向 pip 和 uv 提供只读索引及 wheel。客户端获取镜像内的包时无需访问 GitHub。其他依赖仍需 PyPI 或自己的主源。

服务运行在 Linux amd64 上。Alpine 容器内的用户态 OpenRC 管理 Lighttpd 和调度器，宿主机上的 Nginx 负责 HTTPS、访问控制和限流。容器只向 `127.0.0.1` 发布 HTTP 端口。下面的命令使用 Bash，在包含 `compose.yml` 的目录运行。

## 快速部署

准备 Docker Engine、Compose v2 和可用的 GHCR 标签。宿主机需可访问 GHCR，容器需可通过 HTTPS 访问 GitHub Pages、GitHub Releases、附件 CDN 和可选的 hosts 数据源。为所有历史 wheel 和后续增长留足磁盘空间。全量首次同步可能耗时较长，可先用 `PACKAGES=hpack` 验证网络。

```bash
read -r -p '请输入已发布的镜像标签 ' IMAGE_TAG
export IMAGE_TAG
docker compose config -q
docker compose pull
docker compose up -d
docker compose ps
docker compose logs --tail 100 -f py38deps-mirror
```

按 Ctrl+C 退出日志查看不会停止服务。切换终端前将选定的 `IMAGE_TAG` 写入本机未跟踪的 `.env`，或在新终端重新导出。未设置或为空时 Compose 拒绝启动。首次发布前、GHCR 包尚未公开或网络不可达时，可用下面的本地构建方式。私有 GHCR 包需先使用具备读取权限的凭据登录。

### 首次本地构建

```bash
export IMAGE_TAG=local
docker build --platform linux/amd64 -t "ghcr.io/neanc/py38deps-mirror:$IMAGE_TAG" .
docker compose up -d --pull never
```

Compose 只引用指定标签，不执行构建。构建阶段安装 Alpine 签名软件包，运行阶段使用 UID/GID `10001:10001`、只读根文件系统、空 capabilities 和 `no-new-privileges`。所有持久数据使用命名卷 `py38deps-mirror-data`，挂载到 `/var/lib/py38deps-mirror`。不要添加宿主机路径映射。多实例必须使用不同卷、Compose 项目名和端口，同卷并行启动会被实例锁拒绝。

### 就绪检查

```bash
base="http://127.0.0.1:${PUBLISHED_PORT:-8080}"
curl -fsS "$base/healthz"
curl -fsS "$base/readyz"
curl -fsS "$base/simple/"
```

| 地址 | 行为 |
| --- | --- |
| `/healthz` | HTTP 进程存活时返回 200，供 Docker 健康检查使用 |
| `/readyz` | 首次成功发布前返回 503，完成后返回 200 |
| `/` | 显示上次成功同步时间、项目数、文件数和使用说明 |
| `/simple/` 和 `/simple/<项目名>/` | PEP 503 索引，项目名小写且连续的点、下划线与连字符合并为单个连字符 |
| `/flat/` | 用于 `--find-links` 的所有已发布 wheel |
| `/packages/<sha256>/<文件名>` | 校验后的 wheel，支持 GET、HEAD、Range 和断点续传 |

首次发布前除存活检查外的读请求返回 503。更新失败时继续提供上次成功的镜像。监控需单独检查就绪状态和首页的同步时间，Docker 的 healthy 只表示 HTTP 进程可访问。

## 手动配置宿主机 Nginx

选择一种方式，将相应内容放入已配置域名和证书的 HTTPS `server` 块中。Nginx 需能访问宿主机回环地址，若调整端口，请同时修改 `proxy_pass`。容器不会修改宿主机配置。

### 独立域名

```nginx
location / {
    proxy_pass http://127.0.0.1:8080;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_buffering off;
}
```

### 现有站点的子路径

```nginx
location = /py38deps { return 308 /py38deps/; }
location /py38deps/ {
    proxy_pass http://127.0.0.1:8080/;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_buffering off;
}
```

子路径的 `proxy_pass` 末尾保留斜杠，转发时去掉前缀。所有索引链接均为相对路径。先执行 `nginx -t`，成功后按宿主机运维方式重载，例如 `nginx -s reload`。使用真实域名检查 `/readyz` 及一个包的索引。

## 客户端

将示例域名换成实际域名。使用子路径时设置 `base=https://example.com/py38deps`。

```bash
base=https://py38.example.com
python -m pip install --extra-index-url "$base/simple/" msgspec
uv pip install --extra-index-url "$base/simple/" msgspec
python -m pip download --no-deps --no-index --find-links "$base/flat/" hpack
```

uv 默认优先在首个包含项目的源中选择版本。需要跨源合并候选时可显式使用 `--index-strategy unsafe-best-match`。多源安装存在依赖混淆风险，生产环境应限定可信来源并锁定版本及哈希。只验证本镜像时可使用干净环境和 `--no-index --find-links`。该服务不代理通用 PyPI。

## 配置

Compose 变量 `IMAGE_TAG` 和 `PUBLISHED_PORT` 控制镜像与宿主端口。其余参数按 **显式环境变量 → 卷内 config/mirror.env → 程序默认值** 读取。首次启动创建缺失的配置文件，重启时保留已有内容。文件按每行一个 `KEY=VALUE` 解析，使用 UTF-8、LF，不写 Shell 引号或 `export`。修改参数后执行 `docker compose up -d --force-recreate`。

| 参数 | 默认值 | 用途 |
| --- | --- | --- |
| `IMAGE_TAG` | 必填 | GHCR 镜像标签，禁止空值 |
| `PUBLISHED_PORT` | `8080` | 仅绑定宿主机 127.0.0.1，容器内固定 8080 |
| `PACKAGES` | 空 | 分号分隔项目名，如 `hpack;h2;hyperframe`。空表示所有项目，始终包含入选项目的全部平台与版本 |
| `SYNC_WORKERS` | `4` | 并发下载数，范围 1 到 64 |
| `ENABLE_CRON` | `yes` | 开关后台定时作业，不影响启动同步与首次失败重试 |
| `CRON_SCHEDULE` | `0 * * * *` | 每小时同步，使用五段数字 cron 表达式 |
| `TZ` | `Asia/Shanghai` | 调度和首页时间使用的时区 |
| `ENABLE_HOSTS_UPDATE` | `yes` | 启动和定时刷新快照，关闭后忽略旧快照 |
| `HOSTS_CRON` | `0 3 * * *` | 每日凌晨 3 点刷新 |
| `HOSTS_URL` | `https://cdn.jsdelivr.net/gh/521xueweihan/GitHub520@main/hosts` | 主地址数据源 |
| `HOSTS_URL_FALLBACK` | `https://raw.hellogithub.com/hosts` | 备用数据源 |
| `PROXY_URL` | 空 | 可选上游代理，连接失败时仍会尝试直连 |

例如仅部署三个项目，并每六小时同步一次。

```bash
export PACKAGES='hpack;h2;hyperframe'
export CRON_SCHEDULE='0 */6 * * *'
docker compose up -d --force-recreate
```

恢复全量时使用 `export PACKAGES=''` 并重建容器。若在 `.env` 中填写包含空格的 cron 值，使用单引号。含口令的代理地址会出现在容器配置或卷内，不要提交、截图或公开输出。强制代理环境还需在出口网络限制直连。

### 上游解析与一致性

1. 同步器读取 [flat 页面](https://py38deps.github.io/py38deps/flat/)，下载 GitHub Release 文件。每跳先试显式代理，再用 curl 的 `--resolve` 临时指定 IP，最后使用系统 DNS。保留原始主机名、SNI 与证书校验。
2. `github.com` 只匹配自身。`py38deps.github.io` 缺少精确记录时可使用 `github.io`，`release-assets.githubusercontent.com` 和 `objects.githubusercontent.com` 可使用 `githubusercontent.com`。父域地址可能不适用于子域，失败后回退。更新失败保留上次快照，不修改系统 hosts。
3. 已有文件按 SHA-256 校验，单个 wheel 下载失败后最多重试三次。校验成功才从临时目录移入按摘要区分的路径。整批完成后切换索引指针，旧索引在失败时继续工作。首次同步失败每 60 秒重试。
4. 新索引移除上游撤下或白名单排除的记录。历史 wheel 保留，已知旧地址仍可访问。若需彻底撤回某个包，请先在反代封禁对应路径，再按下方说明重建数据卷。

## 运维

```bash
docker compose logs --tail=100 py38deps-mirror
docker compose exec -T py38deps-mirror python3 -m scripts.mirror_sync sync
docker compose exec -T py38deps-mirror /app/scripts/update-github-hosts.sh
docker compose exec -T py38deps-mirror sh -c 'du -sh "$HOME/public/packages"'
docker compose exec -T py38deps-mirror rc-service --user mirror-http status
docker compose exec -T py38deps-mirror rc-service --user mirror-scheduler status
```

同卷已有同步任务时手动同步会退出，等待当前作业完成即可。连续失败时检查磁盘、代理和上游状态，尝试 `ENABLE_HOSTS_UPDATE=no` 排除地址映射影响。哈希不一致时保留原镜像，核对上游清单，避免跳过校验。

### 升级与回滚

记录当前镜像标签和配置，必要时停机备份命名卷。切换到已验证的目标标签后执行下列命令。回滚时恢复上一标签并重复操作。切换镜像不会回退数据卷内容。

```bash
read -r -p '请输入目标标签 ' IMAGE_TAG
export IMAGE_TAG
docker compose pull
docker compose up -d --force-recreate
docker compose logs --tail 50 py38deps-mirror
curl -fsS "http://127.0.0.1:${PUBLISHED_PORT:-8080}/readyz"
```

### 停止与清理

`docker compose down` 保留数据卷。定期检查磁盘增长。首版不自动清理历史 wheel。若需从零重建，先备份配置和需要保留的数据，确认实例已停止、卷名无误且无其他使用者，再执行 `docker volume rm py38deps-mirror-data`。此命令永久删除该卷中的全部内容。下次启动将重新同步，就绪前返回 503。

## 开发与发布

本地单元测试使用 Python 3.11 或更高版本。Docker 集成验收需要 Linux amd64、可用的 Docker 引擎、Alpine 软件源和上游网络。脚本用临时卷启动空实例，联网同步 hpack 后禁用外部网络，在相同网络命名空间中启动 Nginx、pip 和 uv。验收覆盖重启、哈希、Range、两种路径和访问隔离。

```bash
python3 -m unittest discover -s tests
docker build --platform linux/amd64 -t py38deps:candidate .
sh ci/integration.sh "$(docker image inspect py38deps:candidate --format '{{.Id}}')"
```

PR 只构建和验证。推送合法 Git 标签后，GitHub Actions 校验已通过测试的镜像归档并发布至 `ghcr.io/neanc/py38deps-mirror`。在 master 手动触发使用七位提交短哈希。正式标签不可为 `latest` 或七位十六进制值。首次发布后确认 GHCR 包的可见性，使用实际标签执行拉取测试。仓库公开与包公开需分别确认。
