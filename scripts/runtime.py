"""为用户态 OpenRC 准备配置和定时任务。"""
import os
import re
import subprocess
import sys

from scripts.lib.network import DEFAULTS, settings
from scripts.mirror_sync import ROOT, current


def crontab(cfg):
    """仅接受五段数字 cron 表达式，具体范围由 supercronic 验证。"""
    if cfg["ENABLE_CRON"] == "no":
        return ""
    tasks = [("CRON_SCHEDULE", "python3 -m scripts.mirror_sync sync")]
    if cfg["ENABLE_HOSTS_UPDATE"] == "yes":
        tasks.append(("HOSTS_CRON", "/app/scripts/update-github-hosts.sh"))
    rows = []
    for key, command in tasks:
        value = cfg[key]
        if not re.fullmatch(r"[0-9*/,?-]+(?: +[0-9*/,?-]+){4}", value):
            raise ValueError("无效的调度表达式 " + key)
        rows.append(f"{value} cd /app && {command}\n")
    return "".join(rows)


def prepare():
    """创建卷内运行目录，验证配置后引导服务。"""
    cfg = settings(ROOT)
    for folder in ("runtime", "cache", "tmp", "public", "config/rc/init.d"):
        (ROOT / folder).mkdir(parents=True, exist_ok=True)
    (ROOT / "public/healthz").write_text("ok\n", encoding="ascii")
    (ROOT / "public/readyz").write_text("ready\n", encoding="ascii")
    (ROOT / "config/rc/rc.conf").write_text(
        'rc_env_allow="' + " ".join(DEFAULTS) + ' TMPDIR PYTHONUNBUFFERED PYTHONDONTWRITEBYTECODE"\n',
        encoding="ascii")
    path = ROOT / "runtime/crontab"
    path.write_text(crontab(cfg), encoding="ascii")
    if path.stat().st_size:
        subprocess.run(["supercronic", "-test", str(path)], check=True)
    (ROOT / "runtime/timezone").write_text(cfg["TZ"] + "\n", encoding="utf-8")
    if current(ROOT) is None:
        print("命名卷尚无已发布索引，首次同步完成前返回 503", flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    prepare()
