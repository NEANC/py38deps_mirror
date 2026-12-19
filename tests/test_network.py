"""验证配置优先级和逐跳下载策略。"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.lib.network import Client, addresses, settings, parse_hosts


class NetworkTests(unittest.TestCase):
    def setUp(self):
        """创建独立的卷目录。"""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.config = settings(self.root, {})

    def test_config(self):
        """区分环境未设置与显式空值。"""
        path = self.root / "config/mirror.env"
        path.write_text("PACKAGES=hpack\nSYNC_WORKERS=2\n")
        cfg = settings(self.root, {"PACKAGES": ""})
        self.assertEqual((cfg["PACKAGES"], cfg["SYNC_WORKERS"], cfg["TZ"]), ("", "2", "Asia/Shanghai"))
        self.assertEqual(settings(self.root, {})["PACKAGES"], "hpack")
        for bad in ({"SYNC_WORKERS": "0"}, {"ENABLE_CRON": "maybe"}, {"HOSTS_URL": "http://a"}):
            with self.assertRaises(ValueError):
                settings(self.root, bad)

    def test_hosts(self):
        """精确匹配优先，父域仅作用于固定子域。"""
        hosts = parse_hosts("1.1.1.1 github.io\n8.8.8.8 githubusercontent.com # cdn\n127.0.0.1 github.com\n9.9.9.9 unrelated.com")
        self.assertEqual(hosts, {"github.io": "1.1.1.1", "githubusercontent.com": "8.8.8.8"})
        self.assertEqual(addresses(hosts, "py38deps.github.io"), "1.1.1.1")
        self.assertEqual(addresses(hosts, "release-assets.githubusercontent.com"), "8.8.8.8")
        hosts["py38deps.github.io"] = "8.8.4.4"
        self.assertEqual(addresses(hosts, "py38deps.github.io"), "8.8.4.4")
        self.assertIsNone(addresses(hosts, "unknown.github.io"))

    def test_routes(self):
        """重定向到附件域名后重新选择代理、映射和 DNS。"""
        self.config["PROXY_URL"] = "http://proxy:8080"
        client = Client(self.root, self.config)
        client.hosts = {"github.com": "1.1.1.1", "githubusercontent.com": "8.8.8.8"}
        url = "https://release-assets.githubusercontent.com/object"
        with patch.object(client, "request", side_effect=[OSError(), url, OSError(), OSError(), None]) as request:
            client.fetch("https://github.com/a", self.root / "out")
        self.assertEqual([call.args[2:] for call in request.call_args_list],
                         [("http://proxy:8080", None), (None, "1.1.1.1"), ("http://proxy:8080", None),
                          (None, "8.8.8.8"), (None, None)])
        with patch.object(client, "request", return_value="https://example.org/bad"):
            with self.assertRaises(ValueError):
                client.fetch("https://github.com/a", self.root / "out")

    def test_refresh(self):
        """刷新失败保留上次有效快照。"""
        client = Client(self.root, self.config)
        def respond(url, path, **kwargs):
            """模拟主源失败和备用源成功。"""
            if url == self.config["HOSTS_URL"]:
                raise OSError()
            path.write_text("1.1.1.1 github.com")
        with patch.object(client, "fetch", side_effect=respond):
            client.refresh()
        with patch.object(client, "fetch", side_effect=OSError()):
            with self.assertRaises(OSError):
                client.refresh()
        self.assertEqual(Client(self.root, self.config).hosts, {"github.com": "1.1.1.1"})
        self.config["ENABLE_HOSTS_UPDATE"] = "no"
        self.assertEqual(Client(self.root, self.config).hosts, {})

    def test_refresh_lock(self):
        """刷新与同步可以并行，同卷的第二次刷新必须退出。"""
        from scripts.lib.network import lock
        client = Client(self.root, self.config)
        with lock(self.root), lock(self.root, "hosts"):
            with patch.object(client, "fetch") as fetch:
                with self.assertRaises(BlockingIOError):
                    client.refresh()
                fetch.assert_not_called()
