"""从 py38deps 上游构建经校验的静态镜像。"""
import hashlib
import os
import re
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from html import escape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit
from uuid import uuid4

from scripts.lib.network import Client, lock, settings

FLAT = "https://py38deps.github.io/py38deps/flat/"
PREFIX = "https://github.com/py38deps/py38deps/releases/download/"
ROOT = Path("/var/lib/py38deps-mirror")


def normalize(name):
    """生成 PEP 503 规范项目名。"""
    return re.sub(r"[-_.]+", "-", name).lower()


class WheelList(HTMLParser):
    """解析官方 flat 页的 GitHub Release 下载条目。"""

    def __init__(self):
        """按文件名去重。"""
        super().__init__()
        self.files = {}

    def handle_starttag(self, tag, attrs):
        """要求每个 wheel 具有安全的文件名和唯一的 SHA-256。"""
        if tag != "a":
            return
        url = dict(attrs).get("href") or ""
        parts = urlsplit(url)
        if not parts.path.endswith(".whl"):
            return
        name = unquote(parts.path.rsplit("/", 1)[-1])
        if not url.startswith(PREFIX) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.]*-[A-Za-z0-9_.!+-]+\.whl", name):
            raise ValueError("异常 wheel 链接")
        if not re.fullmatch(r"sha256=[0-9a-f]{64}", parts.fragment):
            raise ValueError("缺少 SHA-256 " + name)
        digest = parts.fragment[7:]
        if name in self.files and self.files[name][1] != digest:
            raise ValueError("同名文件哈希冲突 " + name)
        self.files[name] = (url.partition("#")[0], digest)


def parse(text, packages):
    """过滤项目，避免上游空响应或错误白名单替换可用索引。"""
    parser = WheelList()
    parser.feed(text)
    parser.close()
    projects = {}
    for name, info in sorted(parser.files.items()):
        projects.setdefault(normalize(name.split("-")[0]), {})[name] = info
    wanted = {normalize(p.strip()) for p in packages.split(";") if p.strip()}
    if not projects or wanted - projects.keys():
        raise ValueError("上游索引为空或缺少项目 " + ", ".join(sorted(wanted - projects.keys())))
    return {k: projects[k] for k in sorted(wanted or projects.keys())}


def sha256(path):
    """流式校验本地文件。"""
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def download(root, name, url, digest, fetch):
    """按内容摘要隔离版本，单个文件首次失败后最多重试三次。"""
    dest = root / "public/packages" / digest / name
    if dest.is_file():
        if sha256(dest) == digest:
            return False
        # 先撤下已确认损坏的副本，修复失败时避免继续提供错误字节。
        dest.unlink()
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = root / "tmp" / (name + ".part")
    for attempt in range(4):
        try:
            fetch(url, tmp)
            if sha256(tmp) != digest:
                raise OSError("SHA-256 不匹配")
            tmp.replace(dest)
            return True
        except OSError as exc:
            if attempt == 3:
                raise OSError(f"{name} 下载失败，{exc}") from exc
            time.sleep(2 ** attempt)
        finally:
            tmp.unlink(missing_ok=True)


def current(root):
    """读取已发布的不可变索引目录。"""
    pointer = root / "current"
    if pointer.exists():
        return root / "public/snapshots" / pointer.read_text(encoding="ascii")
    return None


def write_page(folder, title, links, intro=""):
    """生成只使用相对 URL 的静态 HTML。"""
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "index.html").open("w", encoding="utf-8") as page:
        page.write(f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
                   f'<meta name="viewport" content="width=device-width,initial-scale=1">'
                   f'<title>{escape(title)}</title></head><body><h1>{escape(title)}</h1>{intro}\n')
        for href, label in links:
            page.write(f'<a href="{escape(href)}">{escape(label)}</a><br>\n')
        page.write("</body></html>\n")


def wheel_links(files, prefix):
    """让所有下载指向镜像内带摘要的文件路径。"""
    for name, (_, digest) in files.items():
        yield f"{prefix}packages/{digest}/{quote(name)}#sha256={digest}", name


def build_pages(snapshot, projects, total):
    """在非公开暂存区生成整套页面。"""
    write_page(snapshot / "simple", "Simple index", ((p + "/", p) for p in projects))
    for project, files in projects.items():
        write_page(snapshot / "simple" / project, project, wheel_links(files, "../../"))
    flat = (link for files in projects.values() for link in wheel_links(files, "../"))
    write_page(snapshot / "flat", "All wheels", flat)
    stamp = datetime.now().astimezone().isoformat(timespec="seconds")
    intro = (f"<p>上次成功同步 {stamp} · {len(projects)} 个项目 · {total} 个 wheel</p>"
             "<p>安装时将本页的 simple/ 地址作为 pip 的额外索引，保留 PyPI 获取其他依赖。</p>")
    write_page(snapshot, "py38deps 镜像", [("simple/", "项目索引"), ("flat/", "所有 wheel")], intro)


def publish(root, projects, total):
    """先准备完整页面，再切换指针，异常时回收未发布文件。"""
    old = current(root)
    snapshot = root / "public/snapshots" / uuid4().hex
    snapshot.parent.mkdir(parents=True, exist_ok=True)
    stage = root / "tmp/next-index"
    pointer = root / "current.new"
    if stage.exists():
        shutil.rmtree(stage)
    try:
        build_pages(stage, projects, total)
        pointer.write_text(snapshot.name, encoding="ascii")
        stage.replace(snapshot)
        pointer.replace(root / "current")
    finally:
        pointer.unlink(missing_ok=True)
        if stage.exists():
            shutil.rmtree(stage)
        if snapshot.exists() and current(root) != snapshot:
            shutil.rmtree(snapshot)
    for folder in snapshot.parent.iterdir():
        if folder not in (old, snapshot) and re.fullmatch("[a-f0-9]{32}", folder.name):
            shutil.rmtree(folder)


def sync(root, cfg, fetch):
    """锁定整个同步周期，所有目标成功后才发布。"""
    with lock(root):
        tmp = root / "tmp"
        tmp.mkdir(exist_ok=True)
        listing = tmp / "flat.html"
        fetch(FLAT, listing)
        projects = parse(listing.read_text(encoding="utf-8"), cfg["PACKAGES"])
        files = {n: info for group in projects.values() for n, info in group.items()}
        print(f"开始同步 {len(projects)} 个项目，共 {len(files)} 个 wheel", flush=True)
        downloaded = 0
        with ThreadPoolExecutor(max_workers=int(cfg["SYNC_WORKERS"])) as pool:
            jobs = [pool.submit(download, root, n, *info, fetch) for n, info in files.items()]
            try:
                for count, job in enumerate(as_completed(jobs), 1):
                    downloaded += job.result()
                    if count % 25 == 0:
                        print(f"已校验 {count}/{len(files)}，新增 {downloaded}", flush=True)
            except Exception:
                for job in jobs:
                    job.cancel()
                raise
        publish(root, projects, len(files))
        print(f"已发布 {len(files)} 个 wheel，本次下载 {downloaded}", flush=True)


def main():
    """提供手动同步和刷新快照命令。"""
    cfg = settings(ROOT)
    os.environ["TZ"] = cfg["TZ"]
    time.tzset()
    client = Client(ROOT, cfg)
    if sys.argv[1:] == ["hosts"]:
        client.refresh()
        print(f"地址快照包含 {len(client.hosts)} 条记录")
    elif sys.argv[1:] == ["sync"]:
        sync(ROOT, cfg, client.fetch)
    else:
        raise SystemExit("用法 python3 -m scripts.mirror_sync sync|hosts")


if __name__ == "__main__":
    try:
        main()
    except BlockingIOError:
        sys.exit("同卷已有同类操作正在运行")
    except (ValueError, OSError) as error:
        sys.exit(str(error))
