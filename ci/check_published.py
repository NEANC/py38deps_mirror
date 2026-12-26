"""独立比对下载清单、两个 HTTP 索引以及通过镜像读取的全部文件。"""
import hashlib
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit
from urllib.request import urlopen

BASE = "http://127.0.0.1:8080/"


def links(path):
    """读取单个静态页面中的所有相对链接。"""
    with urlopen(BASE + path, timeout=30) as response:
        hrefs = re.findall(r'href="([^"]+)"', response.read().decode())
    assert hrefs and all(":" not in h and not h.startswith("/") for h in hrefs)
    return hrefs


def check_file(item):
    """按上游原始 SHA-256 校验经 HTTP 读取的文件。"""
    url, expected = item
    assert url.startswith(BASE + "packages/" + expected + "/")
    assert url.endswith("#sha256=" + expected)
    with urlopen(url, timeout=60) as response:
        payload = response.read()
    assert hashlib.sha256(payload).hexdigest() == expected, url
    return len(payload)


def check():
    """对齐项目规范名并要求两种页面均精确覆盖上游。"""
    html = Path("/tmp/upstream.html").read_text()
    pairs = re.findall(r'href="[^"]+/([^/"]+\.whl)#sha256=([a-f0-9]{64})"', html)
    expected = {unquote(name): sha for name, sha in pairs}
    assert expected and len(expected) == len(pairs)
    projects = links("simple/")
    flat = [urljoin(BASE + "flat/", link) for link in links("flat/")]
    simple = []
    for project in projects:
        path = "simple/" + project
        for href in links(path):
            name = unquote(urlsplit(href).path.split("/")[-1])
            assert re.sub(r"[-_.]+", "-", name.split("-")[0].lower()) + "/" == project
            simple.append(urljoin(BASE + path, href))
    assert sorted(flat) == sorted(simple) and len(flat) == len(expected)
    items = {unquote(urlsplit(url).path.split("/")[-1]): url for url in flat}
    assert items.keys() == expected.keys()
    with ThreadPoolExecutor(4) as pool:
        size = sum(pool.map(check_file, [(items[name], sha) for name, sha in expected.items()]))
    print(f"全量校验成功，{len(projects)} 个项目，{len(expected)} 个 wheel，共 {size} 字节。")
    print(urlopen(BASE, timeout=10).read().decode())


if __name__ == "__main__":
    check()
