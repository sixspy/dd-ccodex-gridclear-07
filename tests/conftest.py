"""gridclear-07 测试夹具：每场独立临时库；夹具「已封存快照仍改边际价」。"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import app
from db import init_db
from f07_support import FIXTURE_NAME, auth, first_period_id, run_formal


@pytest.fixture
def gc_db(tmp_path, monkeypatch):
    """独立临时库（结算库文件维持现网，测试不落 data/gridclear.db）。"""
    db_file = tmp_path / "gc_f07.db"
    monkeypatch.setattr("db.DB_PATH", db_file)
    init_db()
    yield db_file


@pytest.fixture
def client(gc_db):
    return TestClient(app)


@pytest.fixture
def sealed_snapshot_price_edit_case(client, gc_db):
    """夹具「已封存快照仍改边际价」：关闸→正式出清→封存，随后仍试图改边际价。"""
    headers = auth(client)
    pid = first_period_id(client, headers)
    run = run_formal(client, headers, pid)
    sid = run["snapshot_id"]
    sealed_price = run["marginal_price_yuan_mwh"]
    resp = client.post(f"/api/snapshots/{sid}/seal", headers=headers)
    assert resp.status_code == 200
    return {
        "fixture": FIXTURE_NAME,
        "client": client,
        "db_file": str(gc_db),
        "headers": headers,
        "period_id": pid,
        "snapshot_id": sid,
        "sealed_price": sealed_price,
    }
