"""镜像配置、地址快照与 HTTPS 下载。"""
import ipaddress
import json
import os
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

DEFAULTS = {
    "PACKAGES": "", "SYNC_WORKERS": "4", "TZ": "Asia/Shanghai",
    "ENABLE_CRON": "yes", "CRON_SCHEDULE": "0 * * * *", "PROXY_URL": "",
    "ENABLE_HOSTS_UPDATE": "yes", "HOSTS_CRON": "0 3 * * *",
    "HOSTS_URL": "https://cdn.jsdelivr.net/gh/521xueweihan/GitHub520@main/hosts",
    "HOSTS_URL_FALLBACK": "https://raw.hellogithub.com/hosts",
}
PARENTS = {
    "github.com": None,
    "py38deps.github.io": "github.io",
    "release-assets.githubusercontent.com": "githubusercontent.com",
    "objects.githubusercontent.com": "githubusercontent.com",
}
ALLOWED = set(PARENTS) | {"github.io", "githubusercontent.com"}


@contextmanager
def lock(root, name="sync"):
    """持有进程级卷锁，程序终止时由系统释放。"""
    with (root / f"{name}.lock").open("a+b") as stream:
        if os.name == "nt":
            import msvcrt
            try:
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise BlockingIOError("同类任务正在运行") from exc
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def settings(root, env=None):
    """按环境、卷内纯文本配置、默认值的顺序读取参数。"""
    if env is None:
        env = os.environ
    cfg = DEFAULTS.copy()
    path = root / "config/mirror.env"
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text("".join(f"{k}={v}\n" for k, v in cfg.items()), encoding="utf-8")
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        if not sep or key not in cfg:
            raise ValueError("未知配置项 " + key)
        cfg[key] = value
    cfg.update({key: env[key] for key in cfg if key in env})
    if not 1 <= int(cfg["SYNC_WORKERS"]) <= 64:
        raise ValueError("SYNC_WORKERS 必须在 1 到 64 之间")
    for key in ("ENABLE_CRON", "ENABLE_HOSTS_UPDATE"):
        if cfg[key] not in ("yes", "no"):
            raise ValueError(key + " 应为 yes 或 no")
    for key in ("HOSTS_URL", "HOSTS_URL_FALLBACK"):
        if cfg[key] and not cfg[key].startswith("https://"):
            raise ValueError(key + " 需要 HTTPS")
    if os.name == "posix":
        ZoneInfo(cfg["TZ"])
    return cfg


def parse_hosts(text):
    """只保留支持的 GitHub 域名及公网单播地址。"""
    hosts = {}
    for line in text.splitlines():
        fields = line.partition("#")[0].split()
        if len(fields) < 2:
            continue
        try:
            ip = ipaddress.ip_address(fields[0])
        except ValueError:
            continue
        if ip.is_global and not ip.is_multicast:
            for host in fields[1:]:
                if host in ALLOWED:
                    hosts.setdefault(host, str(ip))
    return hosts


def addresses(hosts, name):
    """只为列出的下载域名选用精确或父域记录。"""
    if name in PARENTS:
        return hosts.get(name) or hosts.get(PARENTS[name])
    return None


class Client:
    """每跳单独调用 curl，始终校验原始服务器证书。"""

    def __init__(self, root, cfg):
        """每轮同步读取一份固定快照。"""
        self.cfg = cfg
        self.snapshot = root / "hosts/snapshot.json"
        self.hosts = {}
        if cfg["ENABLE_HOSTS_UPDATE"] == "yes" and self.snapshot.exists():
            self.hosts = json.loads(self.snapshot.read_text(encoding="utf-8"))

    def refresh(self):
        """从主备数据源获取地址，完整解析后原子发布。"""
        if self.cfg["ENABLE_HOSTS_UPDATE"] == "no":
            return
        with lock(self.snapshot.parent.parent, "hosts"):
            self._refresh()

    def _refresh(self):
        """在独占刷新锁内完成下载和快照替换。"""
        self.snapshot.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self.snapshot.parent) as folder:
            tmp = Path(folder) / "download"
            for key in ("HOSTS_URL", "HOSTS_URL_FALLBACK"):
                if not self.cfg[key]:
                    continue
                try:
                    self.fetch(self.cfg[key], tmp, hosts_source=True)
                    hosts = parse_hosts(tmp.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                if hosts:
                    tmp.write_text(json.dumps(hosts), encoding="utf-8")
                    tmp.replace(self.snapshot)
                    self.hosts = hosts
                    return
        raise OSError("地址刷新失败，保留原快照")

    def fetch(self, url, path, hosts_source=False):
        """逐跳选择显式代理、地址覆盖、系统 DNS，拒绝明文跳转。"""
        for _ in range(8):
            target = urlsplit(url)
            if (target.scheme != "https" or not target.hostname or target.username is not None
                    or not hosts_source and (target.hostname not in PARENTS or target.port not in (None, 443))):
                raise ValueError("不允许的下载目标")
            routes = []
            if self.cfg["PROXY_URL"]:
                routes.append((self.cfg["PROXY_URL"], None))
            ip = None if hosts_source else addresses(self.hosts, target.hostname)
            if ip:
                routes.append((None, ip))
            routes.append((None, None))
            for proxy, address in routes:
                try:
                    redirect = self.request(url, path, proxy, address)
                    break
                except OSError:
                    if not proxy and not address:
                        raise
            if not redirect:
                return
            url = redirect
        raise OSError("重定向次数超限")

    @staticmethod
    def request(url, path, proxy, address):
        """禁止 curl 隐式代理和跟随跳转，签名 URL、代理口令经标准输入传入。"""
        host = urlsplit(url).hostname
        cmd = ["curl", "-q", "-fsS", "--proto", "=https", "--connect-timeout", "10",
               "--max-time", "300", "--speed-time", "30", "--speed-limit", "128",
               "-o", str(path), "-w", "%{response_code} %{redirect_url}", "-K", "-"]
        if address:
            ip = f"[{address}]" if ":" in address else address
            cmd += ["--resolve", f"{host}:443:{ip}"]
        data = f'url = {json.dumps(url)}\nproxy = {json.dumps(proxy or "")}\n'
        env = {k: v for k, v in os.environ.items() if not k.lower().endswith("_proxy")}
        result = subprocess.run(cmd, input=data, capture_output=True, text=True, env=env)
        code, _, location = result.stdout.partition(" ")
        if not result.returncode:
            if code == "200":
                return None
            if code in ("301", "302", "303", "307", "308") and location:
                return location
        raise OSError(f"{host} 下载失败，curl {result.returncode}，HTTP {code}")
