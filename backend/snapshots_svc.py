"""出清快照封存：封存后方许正式结算回写；封存后禁止再改边际价。"""
from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from auth import AuthHeader, require_dispatcher
from db import connect, now_iso, write_audit, write_history

router = APIRouter(tags=["snapshots"])

MARGINAL_EDIT_LOCK_PREFIX = "边际改价互斥"
MARGINAL_EDIT_LOCK_TTL = 300


class MarginalPriceEditIn(BaseModel):
    new_price: float = Field(ge=0)
    reason: str = ""


def _marginal_edit_lock_key(snapshot_id: int) -> str:
    return f"{MARGINAL_EDIT_LOCK_PREFIX}:snapshot:{snapshot_id}"


def _try_acquire_edit_mutex(conn, snapshot_id: int, user: str):
    """边际改价互斥：抢到返回 None；被占且未过期返回持锁行（落败方禁写正式栏）。"""
    key = _marginal_edit_lock_key(snapshot_id)
    cur = conn.execute(
        """INSERT OR IGNORE INTO row_locks(lock_key,holder,acquired_at,ttl_seconds)
           VALUES (?,?,?,?)""",
        (key, user, now_iso(), MARGINAL_EDIT_LOCK_TTL),
    )
    if cur.rowcount == 1:
        return None
    holder = conn.execute(
        "SELECT * FROM row_locks WHERE lock_key=?", (key,)
    ).fetchone()
    if holder:
        acquired = datetime.fromisoformat(holder["acquired_at"])
        if datetime.now() >= acquired + timedelta(seconds=holder["ttl_seconds"]):
            conn.execute("DELETE FROM row_locks WHERE lock_key=?", (key,))
            conn.execute(
                """INSERT INTO row_locks(lock_key,holder,acquired_at,ttl_seconds)
                   VALUES (?,?,?,?)""",
                (key, user, now_iso(), MARGINAL_EDIT_LOCK_TTL),
            )
            return None
    return holder


@router.get("/api/snapshots")
def list_snapshots(authorization: AuthHeader):
    from auth import require_user

    require_user(authorization)
    with connect() as conn:
        rows = conn.execute(
            """SELECT cs.*, dp.period_code, md.trade_date, cr.run_mode
               FROM clearing_snapshots cs
               JOIN delivery_periods dp ON dp.id=cs.period_id
               JOIN market_days md ON md.id=dp.market_day_id
               JOIN clearing_runs cr ON cr.id=cs.run_id
               ORDER BY cs.id DESC"""
        ).fetchall()
    return {"items": [dict(r) for r in rows]}


@router.post("/api/snapshots/{snapshot_id}/seal")
def seal_snapshot(snapshot_id: int, authorization: AuthHeader):
    user = require_dispatcher(authorization)
    with connect() as conn:
        snap = conn.execute(
            "SELECT * FROM clearing_snapshots WHERE id=?",
            (snapshot_id,),
        ).fetchone()
        if not snap:
            raise HTTPException(404, "出清快照不存在")
        if snap["snapshot_status"] == "trial":
            raise HTTPException(409, "试算快照不可封存")
        if snap["snapshot_status"] == "sealed":
            raise HTTPException(409, "快照已封存")
        conn.execute(
            """UPDATE clearing_snapshots SET snapshot_status='sealed', sealed_at=?, sealed_by=?
               WHERE id=?""",
            (now_iso(), user, snapshot_id),
        )
        write_history(
            conn,
            "clearing_snapshots",
            snapshot_id,
            "snapshot_status",
            snap["snapshot_status"],
            "sealed",
            user,
        )
        write_audit(conn, user, "封存出清快照", f"snapshot:{snapshot_id}", {})
        conn.commit()
    return {"id": snapshot_id, "snapshot_status": "sealed"}


@router.post("/api/snapshots/{snapshot_id}/marginal_price")
def edit_marginal_price(
    snapshot_id: int, body: MarginalPriceEditIn, authorization: AuthHeader
):
    """边际价单写口（钉死甲写法）：封存态核验与边际价改写同事务。

    已封则整笔失败、正式边际栏零脏改；并发抢「边际改价互斥」，
    落败方仅记改价争用痕。不设影子改价匣，唯此一写口。
    """
    user = require_dispatcher(authorization)
    with connect() as conn:
        snap = conn.execute(
            "SELECT * FROM clearing_snapshots WHERE id=?",
            (snapshot_id,),
        ).fetchone()
        if not snap:
            raise HTTPException(404, "出清快照不存在")
        if snap["snapshot_status"] == "sealed":
            raise HTTPException(409, "快照已封存，边际价禁改")
        if snap["snapshot_status"] == "trial":
            raise HTTPException(409, "试算快照不落正式链，禁改边际价")

        holder = _try_acquire_edit_mutex(conn, snapshot_id, user)
        if holder is not None:
            write_audit(
                conn,
                user,
                "改价争用",
                _marginal_edit_lock_key(snapshot_id),
                {
                    "snapshot_id": snapshot_id,
                    "holder": holder["holder"],
                    "attempted_price": body.new_price,
                },
            )
            conn.commit()
            raise HTTPException(409, "边际改价互斥争用失败")

        cur = conn.execute(
            """UPDATE clearing_snapshots SET marginal_price=?
               WHERE id=? AND snapshot_status='pending_seal'""",
            (body.new_price, snapshot_id),
        )
        if cur.rowcount == 0:
            conn.rollback()
            raise HTTPException(409, "快照已封存，边际价禁改")
        write_history(
            conn,
            "clearing_snapshots",
            snapshot_id,
            "marginal_price",
            snap["marginal_price"],
            body.new_price,
            user,
        )
        write_audit(
            conn,
            user,
            "改边际价",
            f"snapshot:{snapshot_id}",
            {
                "old": snap["marginal_price"],
                "new": body.new_price,
                "reason": body.reason,
            },
        )
        conn.commit()
    return {
        "id": snapshot_id,
        "marginal_price": body.new_price,
        "snapshot_status": "pending_seal",
    }