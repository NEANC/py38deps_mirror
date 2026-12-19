"""验证容器部署约束和调度参数。"""
import unittest
from pathlib import Path

from scripts.lib.network import DEFAULTS
from scripts.runtime import crontab


class RuntimeTests(unittest.TestCase):
    def test_cron(self):
        """只将五段数字形式的计划写入调度文件。"""
        jobs = crontab(DEFAULTS)
        self.assertIn("0 * * * * ", jobs)
        self.assertIn("0 3 * * * ", jobs)
        self.assertNotIn("hosts", crontab(dict(DEFAULTS, ENABLE_HOSTS_UPDATE="no")))
        self.assertEqual(crontab(dict(DEFAULTS, ENABLE_CRON="no")), "")
        for bad in ("* * * * * echo injected", "*/5 * * * *\nmalicious", "* * * *"):
            with self.assertRaises(ValueError):
                crontab(dict(DEFAULTS, CRON_SCHEDULE=bad))

    def test_compose(self):
        """检查预构建镜像、回环地址和持久卷约束。"""
        text = Path("compose.yml").read_text(encoding="utf-8")
        for required in ("IMAGE_TAG:?", "127.0.0.1", "10001:10001", "read_only: true",
                         "no-new-privileges:true", "py38deps-mirror-data", "cap_drop:"):
            self.assertIn(required, text)
        self.assertNotIn("build:", text)
        self.assertNotIn("type: bind", text)
        for name in DEFAULTS:
            self.assertIn("- " + name + "\n", text)
