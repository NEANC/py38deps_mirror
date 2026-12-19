"""以独立目录和伪上游验证发布的事务边界。"""
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.lib.network import settings
from scripts.mirror_sync import FLAT, PREFIX, sync, lock, parse, current


def link(name, data):
    """生成与上游格式一致的下载条目。"""
    return f'<a href="{PREFIX}v1/{name}-1-py3-none-any.whl#sha256={hashlib.sha256(data).hexdigest()}">file</a>'


class SyncTests(unittest.TestCase):
    def setUp(self):
        """模拟两个项目的发布清单。"""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = settings(self.root, {})
        self.page = link("demo_pkg", b"demo") + link("other", b"other")
        self.downloads = []

    def fetch(self, url, path):
        """记录每次下载并提供稳定的二进制内容。"""
        if url == FLAT:
            path.write_text(self.page, encoding="utf-8")
        else:
            self.downloads.append(url)
            path.write_bytes(b"demo" if "demo_pkg" in url else b"other")

    def test_incremental(self):
        """校验跳过、损坏修复、撤下索引及保留历史文件。"""
        sync(self.root, self.cfg, self.fetch)
        first = current(self.root)
        self.assertIn("demo-pkg/", (first / "simple/index.html").read_text())
        project = (first / "simple/demo-pkg/index.html").read_text()
        self.assertIn("../../packages/", project)
        self.assertNotIn("github.com", project)
        self.assertIn("#sha256=", project)
        self.assertIn("../packages/", (first / "flat/index.html").read_text())
        sync(self.root, self.cfg, self.fetch)
        self.assertEqual(len(self.downloads), 2)
        wheel = next((self.root / "public/packages").rglob("other*.whl"))
        wheel.write_bytes(b"bad")
        sync(self.root, self.cfg, self.fetch)
        self.assertEqual(len(self.downloads), 3)
        self.assertEqual(wheel.read_bytes(), b"other")
        self.page = link("demo_pkg", b"demo")
        sync(self.root, self.cfg, self.fetch)
        self.assertFalse((current(self.root) / "simple/other").exists())
        self.assertTrue(wheel.exists())

    @patch("scripts.mirror_sync.time.sleep")
    def test_failed_publish(self, sleep):
        """同名文件变更后失败，旧索引和旧文件仍然可用。"""
        sync(self.root, self.cfg, self.fetch)
        old = current(self.root)
        self.page = link("other", b"wrong")
        with self.assertRaises(OSError):
            sync(self.root, self.cfg, self.fetch)
        self.assertEqual(len(self.downloads), 6)
        self.assertEqual(sleep.call_count, 3)
        self.assertEqual(old, current(self.root))
        self.assertFalse(list(self.root.rglob("*.part")))
        with self.assertRaises(OSError):
            sync(self.root, self.cfg, self.offline)
        self.assertEqual(old, current(self.root))

    @staticmethod
    def offline(url, path):
        """模拟上游不可用。"""
        raise OSError("offline")

    def test_selection(self):
        """包名归一化并拒绝空索引、缺少哈希或冲突记录。"""
        self.cfg["PACKAGES"] = "DEMO.pkg"
        sync(self.root, self.cfg, self.fetch)
        self.assertEqual(len(self.downloads), 1)
        for page in ("", self.page.replace("#sha256=", "#"), self.page + link("other", b"new")):
            with self.assertRaises(ValueError):
                parse(page, "")
        with self.assertRaises(ValueError):
            parse(self.page, "unknown")

    def test_lock(self):
        """同一卷拒绝重复同步，释放后可重入。"""
        with lock(self.root):
            with self.assertRaises(BlockingIOError):
                with lock(self.root):
                    self.fail()
        with lock(self.root):
            self.assertIsNone(current(self.root))

    def test_interrupted_index(self):
        """写入失败不残留半成品，进程中断留下的暂存目录可恢复。"""
        sync(self.root, self.cfg, self.fetch)
        old = current(self.root)
        stale = self.root / "tmp/next-index"
        stale.mkdir()
        (stale / "unpublished").touch()
        with patch("scripts.mirror_sync.write_page", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                sync(self.root, self.cfg, self.fetch)
        self.assertFalse(stale.exists())
        self.assertEqual(list(old.parent.iterdir()), [old])
        self.assertEqual(current(self.root), old)

    @patch("scripts.mirror_sync.time.sleep")
    def test_bad_local_file_with_failed_repair(self, sleep):
        """离线时已确定损坏的副本不能继续对外提供。"""
        sync(self.root, self.cfg, self.fetch)
        wheel = next((self.root / "public/packages").rglob("other*.whl"))
        wheel.write_bytes(b"bad")
        from scripts.mirror_sync import download
        with self.assertRaises(OSError):
            download(self.root, wheel.name, "unused", wheel.parent.name, self.offline)
        self.assertFalse(wheel.exists())
        sync(self.root, self.cfg, self.fetch)
        self.assertEqual(wheel.read_bytes(), b"other")
