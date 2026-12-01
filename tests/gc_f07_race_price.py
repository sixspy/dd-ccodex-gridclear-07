"""gridclear-07 争用失败测：两路并发抢「边际改价互斥」。

无锁双成即事故：并发双请求同时改同一待封存快照边际价，
须恰好一路 200、另一路 409；落败方仅记改价争用痕，正式边际栏禁写。
"""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

from f07_support import (
    ACTION_CONTENTION,
    LOCK_KEY_PREFIX,
    audit_rows,
    auth,
    first_period_id,
    history_rows,
    read_snapshot,
    run_formal,
)

PRICE_A = 411.1
PRICE_B = 422.2


def test_concurrent_price_edits_exactly_one_wins(client, gc_db):
    headers = auth(client)
    pid = first_period_id(client, headers)
    run = run_formal(client, headers, pid)
    sid = run["snapshot_id"]
    url = f"/api/snapshots/{sid}/marginal_price"
    barrier = threading.Barrier(2)

    def attempt(price):
        barrier.wait()
        return client.post(
            url, headers=headers, json={"new_price": price, "reason": "并发抢改"}
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        resp_a, resp_b = list(pool.map(attempt, [PRICE_A, PRICE_B]))

    statuses = sorted([resp_a.status_code, resp_b.status_code])
    assert statuses == [200, 409], f"无锁双成或双败: {statuses}"

    winner_price = PRICE_A if resp_a.status_code == 200 else PRICE_B
    # 正式边际栏只被赢家写一次
    snap = read_snapshot(str(gc_db), sid)
    assert snap["marginal_price"] == winner_price
    hist = history_rows(str(gc_db), sid)
    assert len(hist) == 1
    assert float(hist[0]["new_value"]) == winner_price
    # 落败方仅留改价争用痕，正式边际栏禁写
    traces = audit_rows(str(gc_db), ACTION_CONTENTION)
    assert len(traces) == 1
    assert LOCK_KEY_PREFIX in traces[0]["target"]
