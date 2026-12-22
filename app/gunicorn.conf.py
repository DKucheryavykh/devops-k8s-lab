import os
from pathlib import Path
import re
import stat
import time

bind = "0.0.0.0:8080"
workers = 2
preload_app = False
control_socket_disable = True
accesslog = None  # Flask emits sanitized JSON access events.
graceful_timeout = 20
worker_tmp_dir = "/tmp"


def on_starting(server):
    # One private directory per master. Never recursively remove a supplied path.
    directory = Path(os.environ.setdefault("PROMETHEUS_MULTIPROC_DIR", "/tmp/app-metrics"))
    directory.mkdir(mode=0o700, exist_ok=True)
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise RuntimeError("Metrics directory must be private and owned by Gunicorn")
    for file in directory.iterdir():
        if re.fullmatch(r"(counter|histogram|gauge_[a-z]+)_[0-9]+\.db", file.name):
            file.unlink()
    os.environ["APP_MASTER_STARTED"] = str(time.monotonic())


def child_exit(server, worker):
    # Remove only live gauges. Counter and histogram files survive worker churn.
    from prometheus_client import multiprocess

    multiprocess.mark_process_dead(worker.pid)
