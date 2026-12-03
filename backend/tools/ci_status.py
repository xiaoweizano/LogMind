"""CI 状态监控：查询 GitHub Actions 运行/任务/日志（走代理 + GCM 凭据）。

用法：
    uv run python tools/ci_status.py                  # 最近一次运行概览
    uv run python tools/ci_status.py --logs           # 下载失败 job 的日志到 .data-ci-<job>.log
    uv run python tools/ci_status.py --run <id>       # 指定运行 ID
凭据来源：git credential fill（Windows 凭据管理器中 GCM 存储的 GitHub token）。
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from typing import Any


def _token() -> str:
    out = subprocess.run(
        ["git", "credential", "fill"],
        input="protocol=https\nhost=github.com\n",
        capture_output=True,
        text=True,
    ).stdout
    for line in out.splitlines():
        if line.startswith("password="):
            return line.split("=", 1)[1]
    raise SystemExit("未找到 GitHub 凭据（git credential fill 为空）")


def _opener() -> tuple[Any, dict[str, str]]:
    proxy = urllib.request.ProxyHandler(
        {"https": os.environ.get("CI_PROXY", "http://192.168.1.2:7890"),
         "http": os.environ.get("CI_PROXY", "http://192.168.1.2:7890")}
    )

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, hdrs, newurl):  # noqa: ANN202
            return None

    return urllib.request.build_opener(proxy, NoRedirect), {}


def _api(opener: Any, headers: dict[str, str], url: str) -> Any:
    req = urllib.request.Request(url, headers=headers)
    return json.load(opener.open(req))


def _get_bytes(opener: Any, headers: dict[str, str], url: str) -> bytes:
    req = urllib.request.Request(url, headers=headers)
    try:
        return opener.open(req).read()
    except urllib.error.HTTPError as e:
        location = e.headers.get("Location") if e.headers else None
        if location:
            # 跨主机签名 URL：不携带 Authorization
            return opener.open(location).read()
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="GitHub Actions 状态监控")
    parser.add_argument("--run", help="运行 ID（缺省取最近一次）")
    parser.add_argument("--logs", action="store_true", help="下载失败 job 日志")
    args = parser.parse_args(argv)

    token = _token()
    opener, headers = _opener()
    headers["Authorization"] = f"Bearer {token}"
    base = "https://api.github.com/repos/xiaoweizano/LogMind"

    if args.run:
        run_id, run_url = args.run, None
    else:
        req = urllib.request.Request(f"{base}/actions/runs?per_page=1")
        runs = json.load(opener.open(req))["workflow_runs"]
        if not runs:
            print("no runs")
            return 1
        run_id = runs[0]["id"]
        run_url = runs[0]["html_url"]

    run_data = _api(opener, headers, f"{base}/actions/runs/{run_id}")
    print(
        f"run {run_id} @{run_data['head_sha'][:7]}: "
        f"{run_data['status']} / {run_data['conclusion']}  {run_url or ''}"
    )

    jobs = _api(opener, headers, f"{base}/actions/runs/{run_id}/jobs")["jobs"]
    failed_job_ids: list[int] = []
    for job in jobs:
        print(f"  JOB {job['name']}: {job['conclusion'] or job['status']}")
        for step in job.get("steps", []):
            state = step.get("conclusion") or step.get("status")
            if state not in ("success", "skipped"):
                print(f"      step [{state}] {step['name']}")
        if job["conclusion"] == "failure":
            failed_job_ids.append(job["id"])

    if args.logs:
        for job_id in failed_job_ids:
            url = f"{base}/actions/jobs/{job_id}/logs"
            try:
                data = _get_bytes(opener, headers, url)
            except urllib.error.HTTPError as e:
                print(f"log download failed for job {job_id}: {e.code}")
                continue
            filename = f".data-ci-job-{job_id}.log"
            with open(filename, "wb") as f:
                f.write(data)
            print(f"saved {filename}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
