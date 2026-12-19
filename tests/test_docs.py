"""验证文档与公开配置、部署入口保持一致。"""
import unittest
from pathlib import Path

from scripts.lib.network import DEFAULTS


class DocumentationTests(unittest.TestCase):
    def test_usage(self):
        """部署说明覆盖全部参数、访问路径及回滚和数据处置。"""
        text = Path("README.md").read_text(encoding="utf-8")
        for key in [*DEFAULTS, "IMAGE_TAG", "PUBLISHED_PORT"]:
            self.assertIn(f"\x60{key}\x60", text)
        for value in ("docker compose up", "docker compose pull", "docker compose logs", "docker build",
                      "ghcr.io/neanc/py38deps-mirror", "回滚", "清理", "location /py38deps/", "location / {",
                      "/healthz", "/readyz", "/simple/", "/flat/", "nginx -t", "scripts.mirror_sync sync"):
            self.assertIn(value, text)
