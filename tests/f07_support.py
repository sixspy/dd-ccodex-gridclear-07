"""gridclear-07 共用助手：夹具「已封存快照仍改边际价」的事故现场搭建与直读库核验。

夹具链路：关申报闸 → 正式出清 → 封存快照 → 仍试图改边际价。
测试只读临时库，绝不动现网 data/gridclear.db。
"""
from __future__ import annotations

import sqlite3

from fastapi.testclient import TestClient

FIXTURE_NAME = "已封存快照仍改边际价"
LOCK_KEY_PREFIX = "边际改价互斥"
ACTION_EDIT = "改边际价"
ACTION_CONTENTION = "改价争用"


def auth(c: TestClient, user: str = "dispatcher", password: str = "grid123") -> dict:
    tok = c.post("/api/login", json={"username": user, "password": password}).json()[
        "token"
    ]
    return {"Authorization": "Bearer " + tok}


def first_period_id(c: TestClient, headers: dict) -> int:
    periods = c.get("/api/market/periods", headers=headers).json()["items"]
    return periods[0]["id"]


def run_formal(c: TestClient, headers: dict, period_id: int) -> dict:
    assert c.post(f"/api/gates/{period_id}/close", headers=headers).status_code == 200
    resp = c.post(
        "/api/clearings/run",
        headers=headers,
        json={"period_id": period_id, "run_mode": "formal"},
    )
    assert resp.status_code == 200
    return resp.json()


def edit_price(c: TestClient, headers: dict, snapshot_id: int, price: float, reason: str):
    return c.post(
        f"/api/snapshots/{snapshot_id}/marginal_price",
        headers=headers,
        json={"new_price": price, "reason": reason},
    )


def _connect(db_file: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_file)
    conn.row_factory = sqlite3.Row
    return conn


def read_snapshot(db_file: str, snapshot_id: int) -> dict:
    with _connect(db_file) as conn:
        row = conn.execute(
            "SELECT * FROM clearing_snapshots WHERE id=?", (snapshot_id,)
        ).fetchone()
    return dict(row) if row else {}


def history_rows(db_file: str, snapshot_id: int, field: str = "marginal_price") -> list[dict]:
    with _connect(db_file) as conn:
        rows = conn.execute(
            """SELECT * FROM change_history
               WHERE table_name='clearing_snapshots' AND row_id=? AND field_name=?
               ORDER BY id""",
            (snapshot_id, field),
        ).fetchall()
    return [dict(r) for r in rows]


def audit_rows(db_file: str, action: str) -> list[dict]:
    with _connect(db_file) as conn:
        rows = conn.execute(
            "SELECT * FROM audit_logs WHERE action=? ORDER BY id", (action,)
        ).fetchall()
    return [dict(r) for r in rows]
