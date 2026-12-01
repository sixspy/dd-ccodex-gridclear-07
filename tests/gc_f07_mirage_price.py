"""gridclear-07 失败测乙：出清看板不得把改价/新试算映成未封存可改假绿。

盯点：封存时刻与边际价栏错位。看板权威边际价须锚定封存快照，
可改标识只在待封存真绿时亮起；与写口修复分属不同服务（读模型侧）。
"""
from __future__ import annotations

from f07_support import auth, edit_price, first_period_id, run_formal


def _dashboard(c, headers, pid):
    return c.get(f"/api/market/dashboard/{pid}", headers=headers).json()


def test_dashboard_authoritative_price_stays_sealed_after_newer_trial(
    sealed_snapshot_price_edit_case,
):
    """封存后又跑低价试算：看板权威价仍是封存价，且不可改（假绿扑灭）。"""
    case = sealed_snapshot_price_edit_case
    c, headers, pid = case["client"], case["headers"], case["period_id"]
    trial = c.post(
        "/api/clearings/run",
        headers=headers,
        json={"period_id": pid, "run_mode": "trial", "price_cap": 100.0},
    )
    assert trial.status_code == 200
    assert trial.json()["marginal_price_yuan_mwh"] != case["sealed_price"]

    board = _dashboard(c, headers, pid)
    assert board["authoritative_marginal_price"] == case["sealed_price"]
    assert board["marginal_price_editable"] is False
    assert board["sealed_snapshot"]["id"] == case["snapshot_id"]


def test_dashboard_not_green_after_rejected_edit(sealed_snapshot_price_edit_case):
    """封存后改价被拒：看板不得把未遂改价映成可改假绿。"""
    case = sealed_snapshot_price_edit_case
    c, headers, pid, sid = (
        case["client"],
        case["headers"],
        case["period_id"],
        case["snapshot_id"],
    )
    resp = edit_price(c, headers, sid, 456.7, "假绿探针")
    assert resp.status_code == 409

    board = _dashboard(c, headers, pid)
    assert board["authoritative_marginal_price"] == case["sealed_price"]
    assert board["marginal_price_editable"] is False


def test_dashboard_editable_true_green_while_pending(client, gc_db):
    """待封存真绿：看板可改标识亮起，改价成功后权威价跟随。"""
    headers = auth(client)
    pid = first_period_id(client, headers)
    run = run_formal(client, headers, pid)

    board = _dashboard(client, headers, pid)
    assert board["marginal_price_editable"] is True
    assert board["authoritative_marginal_price"] == run["marginal_price_yuan_mwh"]

    ok = edit_price(client, headers, run["snapshot_id"], 456.7, "真绿改价")
    assert ok.status_code == 200
    board = _dashboard(client, headers, pid)
    assert board["authoritative_marginal_price"] == 456.7
    assert board["marginal_price_editable"] is True
