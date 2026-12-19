"""守住发布与本地验证之间的边界。"""
import unittest
from pathlib import Path


class DeliveryTests(unittest.TestCase):
    def test_release(self):
        """发布作业只允许加载并校验验证作业产物。"""
        text = Path(".github/workflows/image.yml").read_text(encoding="utf-8")
        build, publish = text.split("\n  publish:\n")
        self.assertIn("ci/integration.sh", build)
        self.assertNotIn("packages: write", build)
        self.assertIn("needs: verify", publish)
        self.assertNotIn("docker build", publish)
        self.assertIn("sha256sum -c", publish)
        self.assertIn("docker load", publish)
        self.assertNotIn(":latest", publish)

    def test_isolation(self):
        """测试客户端与断网镜像共享网络，禁止全局资源清理。"""
        text = Path("ci/integration.sh").read_text(encoding="utf-8")
        self.assertIn("--network none", text)
        self.assertIn("--network container:", text)
        self.assertNotIn("prune", text)
        self.assertIn("mktemp", text)
