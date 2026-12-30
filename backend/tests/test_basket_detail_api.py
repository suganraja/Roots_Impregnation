"""Focused isolated tests for GET /api/global-live/runtime/baskets/{basket_id}.

Covers both current ORM and legacy `global_live_zone_config_history` schemas (root cause of HTTP 500),
multiple visits, null-safe timestamps, and HTTP 404 for unknown baskets.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.api import global_live_runtime as glr_api
from app.database.global_live_models import (
    GlobalBasket,
    GlobalBasketEvent,
    GlobalBasketLink,
    GlobalZoneVisit,
)
from app.database.models import Base


def _make_scope(legacy_history: bool = False):
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    if legacy_history:
        with eng.begin() as conn:
            conn.execute(text("DROP TABLE global_live_zone_config_history"))
            conn.execute(text("""
                CREATE TABLE global_live_zone_config_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    camera_id VARCHAR(40),
                    zone_id VARCHAR(20),
                    config_version INTEGER,
                    previous_points TEXT,
                    current_points TEXT,
                    frame_width INTEGER,
                    frame_height INTEGER,
                    action VARCHAR(40),
                    change_reason TEXT,
                    frame_source TEXT,
                    frame_reference TEXT,
                    frame_metadata TEXT,
                    changed_by_user_id INTEGER,
                    changed_by_username VARCHAR(80),
                    changed_at DATETIME
                )
            """))
            conn.execute(text("""
                INSERT INTO global_live_zone_config_history
                (camera_id, zone_id, config_version, current_points, frame_width, frame_height, action, change_reason, changed_at)
                VALUES ('CAM-01', 'Z1', 1, '[[10,10],[100,10],[100,100]]', 2560, 1440, 'SAVED', 'initial', '2026-12-28 08:00:00')
            """))
    Session = sessionmaker(bind=eng)

    @contextmanager
    def _scope():
        s = Session()
        try:
            yield s
            s.commit()
        except Exception:
            s.rollback()
            raise
        finally:
            s.close()

    return _scope


def test_basket_detail_succeeds_on_legacy_zone_history_schema(monkeypatch):
    scope = _make_scope(legacy_history=True)
    monkeypatch.setattr(glr_api, "session_scope", scope)
    t0 = datetime(2026, 12, 28, 8, 0, 0)
    with scope() as db:
        b = GlobalBasket(
            basket_id="BASKET-20261228-0003",
            batch_id="BATCH-20261228-002",
            current_zone="Z1",
            current_camera_id="CAM-01",
            status="ACTIVE",
            tracking_status="TRACKING",
            confidence=0.94,
            first_seen_at=t0,
            last_seen_at=t0 + timedelta(minutes=2),
            process_state={"basket_no": 1, "visited_zones": ["Z1"]},
        )
        db.add(b)
        db.flush()
        db.add(GlobalBasketLink(
            global_basket_id=b.id, camera_id="CAM-01", local_track_id="s1:5",
            link_generation=1, confidence=0.94, link_status="CONFIRMED",
            first_seen_at=t0, last_seen_at=t0 + timedelta(minutes=2),
        ))
        db.add(GlobalZoneVisit(
            global_basket_id=b.id, camera_id="CAM-01", zone_id="Z1",
            process_key="VIP", visit_no=1, entry_at=t0,
        ))
        db.add(GlobalZoneVisit(
            global_basket_id=b.id, camera_id="CAM-01", zone_id="Z1",
            process_key="VIP", visit_no=2, entry_at=t0 + timedelta(minutes=1),
        ))
        db.add(GlobalBasketEvent(
            global_basket_id=b.id, event_key="EV-1", event_type="ZONE_ENTER",
            camera_id="CAM-01", zone_id="Z1", occurred_at=t0, detail={},
        ))

    res = glr_api.basket_detail("BASKET-20261228-0003", user=SimpleNamespace(username="tester"))
    assert res["basket_id"] == "BASKET-20261228-0003"
    assert len(res["visits"]) == 2
    assert len(res["zone_config_history"]) == 1
    assert res["zone_config_history"][0]["version"] == 1


def test_basket_detail_unknown_id_returns_404(monkeypatch):
    monkeypatch.setattr(glr_api, "session_scope", _make_scope(legacy_history=False))
    with pytest.raises(HTTPException) as exc:
        glr_api.basket_detail("BASKET-DOES-NOT-EXIST", user=SimpleNamespace(username="tester"))
    assert exc.value.status_code == 404
