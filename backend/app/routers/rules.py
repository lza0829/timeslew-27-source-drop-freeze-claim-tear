from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.db import db
from app.services.common import row_to_dict
from app.services import drop_veil

router = APIRouter(tags=["钟规"])


class RulesPatch(BaseModel):
    default_mode: str | None = None
    step_threshold_ms: int | None = None
    slew_rate_ppm: int | None = None
    stamp_follow: str | None = None
    source_down_policy: str | None = None
    auto_unfreeze: int | None = None


def _panel_rules_get_impl():
    with db() as conn:
        return row_to_dict(conn.execute("SELECT * FROM clock_rules WHERE id=1").fetchone())


def _panel_rules_impl(body: RulesPatch):
    with db() as conn:
        row = conn.execute("SELECT * FROM clock_rules WHERE id=1").fetchone()
        if not row:
            raise HTTPException(404, "钟规不存在")
        default_mode = body.default_mode or row["default_mode"]
        step_threshold_ms = body.step_threshold_ms if body.step_threshold_ms is not None else row["step_threshold_ms"]
        slew_rate_ppm = body.slew_rate_ppm if body.slew_rate_ppm is not None else row["slew_rate_ppm"]
        stamp_follow = body.stamp_follow or row["stamp_follow"]
        source_down_policy = body.source_down_policy or row["source_down_policy"]
        auto_unfreeze = body.auto_unfreeze if body.auto_unfreeze is not None else row["auto_unfreeze"]
        if default_mode not in ("步进", "缓变"):
            raise HTTPException(400, "default_mode 只能是 步进 或 缓变")
        if stamp_follow not in ("跟新钟", "跟旧钟"):
            raise HTTPException(400, "stamp_follow 只能是 跟新钟 或 跟旧钟")
        if source_down_policy not in ("冻结", "切源"):
            raise HTTPException(400, "source_down_policy 只能是 冻结 或 切源")
        conn.execute(
            """
            UPDATE clock_rules SET default_mode=?, step_threshold_ms=?, slew_rate_ppm=?,
                                   stamp_follow=?, source_down_policy=?, auto_unfreeze=?
            WHERE id=1
            """,
            (default_mode, step_threshold_ms, slew_rate_ppm, stamp_follow,
             source_down_policy, auto_unfreeze),
        )
        return row_to_dict(conn.execute("SELECT * FROM clock_rules WHERE id=1").fetchone())

@router.patch("/钟规")
def patch_rules(body: RulesPatch):
    out = _panel_rules_impl(body)
    if not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    with db() as _sc:
        return drop_veil.after_policy(_sc, out)

@router.get("/钟规")
def get_rules():
    out = _panel_rules_get_impl()
    with db() as _sc:
        return drop_veil.overlay_overview(out, _sc)

