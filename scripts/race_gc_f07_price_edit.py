"""gridclear-07 并发双请求·压迫脚本：race_gc_f07_price_edit。

P6 压迫目标 >110：本脚本以 N=120 路并发抢「边际改价互斥」单写口。
断言：恰好 1 路 200、其余 409；正式边际栏只落赢家价；
改价痕恰 1 条、改价争用痕恰 N-1 条。独立临时库，不动现网结算库。

用法：python scripts/race_gc_f07_price_edit.py
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
N = 120  # P6 压迫目标：并发路数 >110
ACTION_EDIT = "改边际价"
ACTION_CONTENTION = "改价争用"
LOCK_KEY_PREFIX = "边际改价互斥"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_health(client: httpx.Client, deadline_s: float = 30.0) -> None:
    t0 = time.time()
    while time.time() - t0 < deadline_s:
        try:
            if client.get("/api/health").status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.3)
    raise RuntimeError("服务未就绪")


def main() -> int:
    tmp = tempfile.mkdtemp(prefix="gc_f07_race_")
    db_file = Path(tmp) / "race.db"
    env = {**os.environ, "GRIDCLEAR_DB_PATH": str(db_file)}
    port = free_port()
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app:app",
            "--app-dir",
            "backend",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=ROOT,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    rc = 1
    try:
        base = f"http://127.0.0.1:{port}"
        limits = httpx.Limits(max_connections=N + 10, max_keepalive_connections=N + 10)
        with httpx.Client(base_url=base, timeout=60.0, limits=limits) as client:
            wait_health(client)
            tok = client.post(
                "/api/login", json={"username": "dispatcher", "password": "grid123"}
            ).json()["token"]
            headers = {"Authorization": "Bearer " + tok}
            pid = client.get("/api/market/periods", headers=headers).json()["items"][0]["id"]
            assert client.post(f"/api/gates/{pid}/close", headers=headers).status_code == 200
            run = client.post(
                "/api/clearings/run",
                headers=headers,
                json={"period_id": pid, "run_mode": "formal"},
            ).json()
            sid = run["snapshot_id"]
            url = f"/api/snapshots/{sid}/marginal_price"

            barrier = threading.Barrier(N)

            def attempt(i: int):
                barrier.wait()
                r = client.post(
                    url,
                    headers=headers,
                    json={"new_price": 100.0 + i, "reason": f"P6压迫第{i}路"},
                )
                return i, r.status_code

            t0 = time.time()
            with ThreadPoolExecutor(max_workers=N) as pool:
                results = list(pool.map(attempt, range(N)))
            elapsed = time.time() - t0

            winners = [(i, s) for i, s in results if s == 200]
            losers = [(i, s) for i, s in results if s == 409]
            others = [(i, s) for i, s in results if s not in (200, 409)]
            assert not others, f"异常状态: {others[:5]}"
            assert len(winners) == 1, f"须恰好一路 200，实际 {len(winners)}: {winners[:5]}"
            assert len(losers) == N - 1, f"落败方须 {N - 1} 路 409，实际 {len(losers)}"

            win_price = 100.0 + winners[0][0]
            snaps = client.get("/api/snapshots", headers=headers).json()["items"]
            snap = next(s for s in snaps if s["id"] == sid)
            assert snap["marginal_price"] == win_price, (
                f"正式边际栏须落赢家价 {win_price}，实际 {snap['marginal_price']}"
            )
            hist = client.get(
                "/api/audit/history",
                headers=headers,
                params={"table": "clearing_snapshots", "limit": 300},
            ).json()["items"]
            price_hist = [h for h in hist if h["field_name"] == "marginal_price" and h["row_id"] == sid]
            assert len(price_hist) == 1, f"改价痕须恰 1 条，实际 {len(price_hist)}"
            assert float(price_hist[0]["new_value"]) == win_price
            contention = client.get(
                "/api/audit/logs",
                headers=headers,
                params={"action": ACTION_CONTENTION, "limit": 300},
            ).json()["items"]
            assert len(contention) == N - 1, (
                f"改价争用痕须恰 {N - 1} 条，实际 {len(contention)}"
            )
            assert all(LOCK_KEY_PREFIX in c["target"] for c in contention)
            edits = client.get(
                "/api/audit/logs",
                headers=headers,
                params={"action": ACTION_EDIT, "limit": 300},
            ).json()["items"]
            assert len(edits) == 1, f"改边际价审计须恰 1 条，实际 {len(edits)}"

            print(f"race_gc_f07_price_edit: N={N} 并发 耗时 {elapsed:.2f}s")
            print(f"  赢家: 第{winners[0][0]}路 价={win_price} (恰 1 路 200)")
            print(f"  落败: {len(losers)} 路 409，仅记改价争用痕 {len(contention)} 条")
            print(f"  正式边际栏: {snap['marginal_price']} == 赢家价，改价痕 {len(price_hist)} 条")
            print("PASS: 边际改价互斥无锁双成已堵，正式栏零脏写")
            rc = 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
    return rc


if __name__ == "__main__":
    sys.exit(main())
