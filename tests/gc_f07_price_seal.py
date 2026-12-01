"""gridclear-07 失败测甲：封存后改价不得再写 formal 边际栏。

主链路「封存后禁止再改边际价」，钉死甲写法（单写口）：
封存态核验与边际价改写同事务，已封则整笔失败、正式边际栏零脏改。
"""
from __future__ import annotations

from f07_support import (
    ACTION_EDIT,
    audit_rows,
    auth,
    edit_price,
    first_period_id,
    history_rows,
    read_snapshot,
    run_formal,
)

NEW_PRICE = 456.7


def test_sealed_snapshot_rejects_marginal_price_edit(sealed_snapshot_price_edit_case):
    """封存后改价 → 409，正式边际栏与封存戳原地不动（同事务可断言）。"""
    case = sealed_snapshot_price_edit_case
    c, headers, sid = case["client"], case["headers"], case["snapshot_id"]
    resp = edit_price(c, headers, sid, NEW_PRICE, "封存后试图改价")
    assert resp.status_code == 409

    snap = read_snapshot(case["db_file"], sid)
    assert snap["marginal_price"] == case["sealed_price"]
    assert snap["snapshot_status"] == "sealed"
    assert snap["sealed_at"]
    # 正式边际栏零脏改：无任何 marginal_price 改价痕
    assert history_rows(case["db_file"], sid) == []


def test_post_seal_edit_attempt_does_not_drift_settlement(sealed_snapshot_price_edit_case):
    """封存→正式结算入账→改价被拒：结算流水与封存边际价不漂移。"""
    case = sealed_snapshot_price_edit_case
    c, headers, pid, sid = (
        case["client"],
        case["headers"],
        case["period_id"],
        case["snapshot_id"],
    )
    post = c.post("/api/settlements/post_formal", headers=headers, json={"period_id": pid})
    assert post.status_code == 200

    resp = edit_price(c, headers, sid, NEW_PRICE, "对账漂移源")
    assert resp.status_code == 409

    ledger = c.get("/api/settlements/ledger", headers=headers).json()["items"]
    formal = [r for r in ledger if r["period_id"] == pid and r["entry_kind"] == "formal"]
    assert formal, "正式结算须已入账"
    assert all(r["price_yuan_mwh"] == case["sealed_price"] for r in formal)
    snap = read_snapshot(case["db_file"], sid)
    assert snap["marginal_price"] == case["sealed_price"]


def test_pending_snapshot_edit_then_seal_then_edit_blocked(client, gc_db):
    """待封存真绿可改并留痕；封存后同一写口整笔拒写。"""
    headers = auth(client)
    pid = first_period_id(client, headers)
    run = run_formal(client, headers, pid)
    sid = run["snapshot_id"]
    old_price = run["marginal_price_yuan_mwh"]

    ok = edit_price(client, headers, sid, NEW_PRICE, "封前核价")
    assert ok.status_code == 200
    snap = read_snapshot(str(gc_db), sid)
    assert snap["marginal_price"] == NEW_PRICE
    hist = history_rows(str(gc_db), sid)
    assert len(hist) == 1
    assert float(hist[0]["old_value"]) == old_price
    assert float(hist[0]["new_value"]) == NEW_PRICE

    assert client.post(f"/api/snapshots/{sid}/seal", headers=headers).status_code == 200
    blocked = edit_price(client, headers, sid, 999.0, "封存后再改")
    assert blocked.status_code == 409
    snap = read_snapshot(str(gc_db), sid)
    assert snap["marginal_price"] == NEW_PRICE
    assert len(history_rows(str(gc_db), sid)) == 1


def test_trial_snapshot_edit_rejected(client, gc_db):
    """试算快照不落正式封存链，改价同样整笔拒写。"""
    headers = auth(client)
    pid = first_period_id(client, headers)
    run = client.post(
        "/api/clearings/run",
        headers=headers,
        json={"period_id": pid, "run_mode": "trial"},
    ).json()
    resp = edit_price(client, headers, run["snapshot_id"], NEW_PRICE, "试算改价")
    assert resp.status_code == 409


def test_edit_audit_trail_written_on_success(client, gc_db):
    """单写口改价成功须留「改边际价」审计痕。"""
    headers = auth(client)
    pid = first_period_id(client, headers)
    run = run_formal(client, headers, pid)
    sid = run["snapshot_id"]
    ok = edit_price(client, headers, sid, NEW_PRICE, "留痕核对")
    assert ok.status_code == 200
    audits = audit_rows(str(gc_db), ACTION_EDIT)
    assert len(audits) == 1
    assert audits[0]["target"] == f"snapshot:{sid}"
