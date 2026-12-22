import os
import signal
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

from prometheus_client.parser import text_string_to_metric_families


def wait_for(condition):
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.05)
    raise AssertionError("Gunicorn did not reach the expected state")


def test_multiprocess(tmp_path):
    directory = tmp_path / "metrics"
    directory.mkdir(mode=0o700)
    stale = directory / "counter_99999999.db"
    stale.touch()
    keep = directory / "keep.txt"
    keep.touch()
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        fd = listener.fileno()
        master = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "gunicorn",
                "-c",
                "gunicorn.conf.py",
                "--bind",
                f"fd://{fd}",
                "app:app",
            ],
            cwd=Path(__file__).resolve().parents[1] / "app",
            env={**os.environ, "PROMETHEUS_MULTIPROC_DIR": str(directory)},
            pass_fds=(fd,),
        )

    def workers():
        children = Path(f"/proc/{master.pid}/task/{master.pid}/children")
        return set(map(int, children.read_text().split()))

    def get(path):
        url = f"http://127.0.0.1:{port}{path}"
        with build_opener(ProxyHandler({})).open(url, timeout=4) as response:
            assert response.status == 200
            return response.read().decode()

    def scrape():
        text = get("/metrics")
        assert "process_cpu_seconds" not in text and "process_resident_memory" not in text
        values = {}
        for family in text_string_to_metric_families(text):
            for sample in family.samples:
                if sample.name.endswith(("_total", "_count", "_sum")):
                    assert sample.name not in values
                    values[sample.name] = sample.value
        return values

    try:
        wait_for(lambda: len(workers()) == 2)
        assert not stale.exists() and keep.exists()
        assert scrape().get("app_requests_total", 0) == 0
        original = workers()
        with ThreadPoolExecutor(max_workers=10) as pool:
            futures = [pool.submit(get, "/") for _ in range(120)]
            observations = [scrape().get("app_requests_total", 0) for _ in range(8)]
            for future in futures:
                future.result()
        assert observations == sorted(observations)
        assert all((directory / f"counter_{pid}.db").exists() for pid in original)
        counts = scrape()
        assert counts["app_requests_total"] == 120
        assert counts["app_request_duration_seconds_count"] == 120
        assert counts["app_request_duration_seconds_sum"] > 0
        victim = next(iter(original))
        os.kill(victim, signal.SIGTERM)
        wait_for(lambda: len(workers()) == 2 and victim not in workers())
        assert not (directory / f"gauge_livemostrecent_{victim}.db").exists()
        assert scrape() == counts
        get("/")
        assert scrape()["app_requests_total"] == 121
    finally:
        master.terminate()
        try:
            master.wait(timeout=10)
        except subprocess.TimeoutExpired:
            master.kill()
            master.wait()
    assert master.returncode == 0
