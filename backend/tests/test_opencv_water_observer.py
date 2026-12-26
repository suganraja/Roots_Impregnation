"""Isolated OpenCV TankWaterObserver tests covering synthetic water scenarios 1-11."""
from __future__ import annotations

from datetime import timedelta

import cv2
import numpy as np
import pytest

from app.core.time_utils import utc_now
from app.database.global_live_models import TankWaterConfig, TankWaterCycle, TankWaterEvent
from app.database.session import init_db, session_scope
from app.services.tank_water_observer import TankWaterObserver, classify_water_roi
from app.services.water_monitoring_service import get_water_status
from app.zones.geometry import Zone, ZoneSet
from app.zones.store import CAMERA_ZONE_MAP, ZONE_DEFINITIONS


@pytest.fixture(autouse=True)
def _clean_water_tables():
    init_db()
    with session_scope() as db:
        for model in (TankWaterEvent, TankWaterCycle, TankWaterConfig):
            db.query(model).delete()
    yield
    with session_scope() as db:
        for model in (TankWaterEvent, TankWaterCycle, TankWaterConfig):
            db.query(model).delete()


def _make_water_frame(level_frac: float, seed: int = 0) -> np.ndarray:
    """Create a 640x360 synthetic frame with textured water ripples over the bottom `level_frac` of ROI."""
    rng = np.random.default_rng(seed)
    frame = np.full((360, 640, 3), 165, dtype=np.uint8)
    y_top, y_bot = 60, 300
    water_start = int(y_bot - (y_bot - y_top) * max(0.0, min(1.0, level_frac)))
    if water_start < y_bot:
        # Textured water surface with ripples/gradients
        band = rng.integers(60, 210, size=(y_bot - water_start, 240, 3), dtype=np.uint8)
        for row in range(0, band.shape[0], 6):
            band[row : row + 2, :, :] = 230
        frame[water_start:y_bot, 100:340] = band
    return frame


def test_opencv_water_scenarios_1_to_11():
    z1 = Zone("Z1", "VIP Tank", "VIP", 1, "#EF4444", [[100, 60], [340, 60], [340, 300], [100, 300]], 640, 360)
    z2 = Zone("Z2", "Drain Tank 1", "Draining", 2, "#F97316", [[380, 60], [580, 60], [580, 300], [380, 300]], 640, 360)
    cam1_zones = ZoneSet([z1, z2])

    obs = TankWaterObserver(confirm_frames=3, min_confirm_span_s=2.0, min_interval_s=0.0)
    t0 = utc_now()

    # 1 & 9. Stable visible water + consecutive-frame confirmation (not from 1 frame)
    f_water = _make_water_frame(0.95, seed=1)
    assert obs.observe_camera_frame("CAM-01", f_water, cam1_zones, at=t0) == {}
    assert obs.observe_camera_frame("CAM-01", _make_water_frame(0.95, seed=2), cam1_zones, at=t0 + timedelta(seconds=1.1)) == {}
    committed = obs.observe_camera_frame("CAM-01", _make_water_frame(0.95, seed=3), cam1_zones, at=t0 + timedelta(seconds=2.2))
    assert committed == {"Z1": "WATER_FILLED"}  # 10. Z2 is excluded!

    # 5. Single-frame reflection/glare spike must NOT cause false transition
    glare = np.full((360, 640, 3), 252, dtype=np.uint8)
    assert obs.observe_camera_frame("CAM-01", glare, cam1_zones, at=t0 + timedelta(seconds=5)) == {}
    with session_scope() as db:
        st = {s["zone_id"]: s for s in get_water_status(db)}
        assert st["Z1"]["state"] == "WATER_FILLED"

    # 2. Water surface gradually decreasing -> WATER_DRAINING
    for step, frac in enumerate((0.80, 0.65, 0.50)):
        res = obs.observe_camera_frame(
            "CAM-01",
            _make_water_frame(frac, seed=10 + step),
            cam1_zones,
            at=t0 + timedelta(seconds=10 + step * 1.1),
        )
    assert res == {"Z1": "WATER_DRAINING"}

    # 4. Empty tank -> TANK_EMPTY (sharp tank floor drain outline, low ripple texture)
    f_empty = np.full((360, 640, 3), 175, dtype=np.uint8)
    cv2.rectangle(f_empty, (190, 150), (250, 210), (145, 145, 145), 2)
    for step in range(4):
        res = obs.observe_camera_frame(
            "CAM-01", f_empty, cam1_zones, at=t0 + timedelta(seconds=20 + step * 1.1)
        )
    assert res == {"Z1": "TANK_EMPTY"}

    # 3. Water surface gradually increasing -> REFILL_IN_PROGRESS
    for step, frac in enumerate((0.20, 0.45, 0.70)):
        res = obs.observe_camera_frame(
            "CAM-01",
            _make_water_frame(frac, seed=20 + step),
            cam1_zones,
            at=t0 + timedelta(seconds=30 + step * 1.1),
        )
    assert res == {"Z1": "REFILL_IN_PROGRESS"}

    # 6 & 8. Steam / poor visibility / blurred frame -> VISUAL_UNCERTAIN
    steam = cv2.GaussianBlur(_make_water_frame(0.5, seed=30), (31, 31), 15)
    raw_state, _, _ = classify_water_roi(steam, z1)
    assert raw_state == "VISUAL_UNCERTAIN"
    for step in range(3):
        res = obs.observe_camera_frame(
            "CAM-01", steam, cam1_zones, at=t0 + timedelta(seconds=40 + step * 1.1)
        )
    assert res == {"Z1": "VISUAL_UNCERTAIN"}

    # 7. Camera offline -> CAMERA_OFFLINE without touching Z2
    assert obs.observe_camera_offline("CAM-01", at=t0 + timedelta(seconds=50)) == ["Z1"]
    assert obs.observe_camera_offline("CAM-02", at=t0 + timedelta(seconds=50)) == []
    with session_scope() as db:
        st = {s["zone_id"]: s for s in get_water_status(db)}
        assert st["Z1"]["camera_offline"] is True
        assert "Z2" not in st and "Z3" not in st

    # 11. Z2/Z3 remain intact in basket process-zone definitions
    assert "Z2" in ZONE_DEFINITIONS and "Z3" in ZONE_DEFINITIONS
    assert CAMERA_ZONE_MAP["CAM-01"] == ["Z1", "Z2"]
    assert CAMERA_ZONE_MAP["CAM-02"] == ["Z3"]


def test_adversarial_vibration_shadows_partial_occlusion_freeze_and_all_five_tanks():
    obs = TankWaterObserver(confirm_frames=3, min_confirm_span_s=2.0, min_interval_s=0.0)
    z1 = Zone("Z1", "VIP Tank", "VIP", 1, "#EF4444", [[100, 60], [340, 60], [340, 300], [100, 300]], 640, 360)
    cam1 = ZoneSet([z1])
    t0 = utc_now()

    # Confirm static water baseline
    base_water = _make_water_frame(0.95, seed=101)
    for i in range(3):
        obs.observe_camera_frame("CAM-01", base_water, cam1, at=t0 + timedelta(seconds=i * 1.1))
    assert obs._confirmed_state.get("Z1") == "WATER_FILLED"
    saved_ratio = obs._prev_surface_ratio["Z1"]

    # Camera vibration (1-2px horizontal/vertical jitter) must NOT falsely trigger DRAINING or FILLING
    for i in range(4):
        dx = 2 if i % 2 == 0 else -2
        dy = 1 if i % 2 == 0 else -1
        M = np.float32([[1, 0, dx], [0, 1, dy]])
        shaken = cv2.warpAffine(base_water, M, (640, 360), borderMode=cv2.BORDER_REPLICATE)
        res = obs.observe_camera_frame("CAM-01", shaken, cam1, at=t0 + timedelta(seconds=10 + i * 1.1))
        assert res == {}

    # Sudden shadow / lighting shift (brightness drop > 25) -> VISUAL_UNCERTAIN, baseline preserved
    pre_shadow_ratio = obs._prev_surface_ratio["Z1"]
    shadowed = np.clip(base_water.astype(np.int16) - 55, 0, 255).astype(np.uint8)
    raw_shadow, _, shadow_cues = classify_water_roi(
        shadowed, z1, prev_gray=obs._prev_gray["CAM-01"], prev_surface_ratio=pre_shadow_ratio, prev_mean_v=obs._prev_mean_v["Z1"]
    )
    assert raw_shadow == "VISUAL_UNCERTAIN"
    assert shadow_cues["reason"] == "sudden_lighting_or_shadow_shift"
    obs.observe_camera_frame("CAM-01", shadowed, cam1, at=t0 + timedelta(seconds=20))
    assert obs._prev_surface_ratio["Z1"] == pre_shadow_ratio

    # Partial tank occlusion (>45% dark block inside ROI) -> VISUAL_UNCERTAIN
    occluded = base_water.copy()
    occluded[60:210, 100:340] = 5
    raw_occ, _, _ = classify_water_roi(occluded, z1)
    assert raw_occ == "VISUAL_UNCERTAIN"

    # Frame freeze (identical frame repeated) -> no false transitions
    for i in range(4):
        assert obs.observe_camera_frame("CAM-01", base_water, cam1, at=t0 + timedelta(seconds=30 + i * 1.1)) == {}

    # Empty tank with darker floor (mean_v=95) -> TANK_EMPTY
    dark_floor = np.full((360, 640, 3), 95, dtype=np.uint8)
    cv2.rectangle(dark_floor, (190, 150), (250, 210), (40, 40, 40), 2)
    raw_empty, _, _ = classify_water_roi(dark_floor, z1)
    assert raw_empty == "TANK_EMPTY"

    # All 5 monitored tanks (Z1, Z4, Z5, Z6, Z7) across CAM-01, CAM-03, CAM-04, CAM-05
    for cam_id, zid in (("CAM-03", "Z4"), ("CAM-04", "Z5"), ("CAM-05", "Z6"), ("CAM-05", "Z7")):
        z = Zone(zid, zid, "Process", 1, "#22C55E", [[100, 60], [340, 60], [340, 300], [100, 300]], 640, 360)
        zs = ZoneSet([z])
        for i in range(3):
            obs.observe_camera_frame(cam_id, _make_water_frame(0.95, seed=200 + i), zs, at=t0 + timedelta(seconds=40 + i * 1.1))
    with session_scope() as db:
        st = {s["zone_id"]: s for s in get_water_status(db)}
        assert set(st.keys()) == {"Z1", "Z4", "Z5", "Z6", "Z7"}
        for zid in ("Z4", "Z5", "Z6", "Z7"):
            assert st[zid]["state"] == "WATER_FILLED"
            assert st[zid]["verification_status"] == "CAMERA_CONFIRMED"


def test_basket_and_crane_occlusion_for_all_five_monitored_tanks():
    tanks = (
        ("CAM-01", "Z1"),
        ("CAM-03", "Z4"),
        ("CAM-04", "Z5"),
        ("CAM-05", "Z6"),
        ("CAM-05", "Z7"),
    )
    obs = TankWaterObserver(confirm_frames=3, min_confirm_span_s=2.0, min_interval_s=0.0)
    t0 = utc_now()

    for idx, (cam_id, zid) in enumerate(tanks):
        z = Zone(zid, zid, "Process", 1, "#22C55E", [[100, 60], [340, 60], [340, 300], [100, 300]], 640, 360)
        zs = ZoneSet([z])
        base = _make_water_frame(0.95, seed=300 + idx)
        base_copy = base.copy()

        # Establish WATER_FILLED baseline
        for f_i in range(3):
            obs.observe_camera_frame(cam_id, base, zs, at=t0 + timedelta(seconds=idx * 100 + f_i * 1.1))
        assert obs._confirmed_state[zid] == "WATER_FILLED"

        # 1 & 2. Loaded / empty basket entering, stationary, moving, partially covering, and leaving
        # Paint a synthetic textured basket inside [140, 100, 240, 200] (~17% of ROI) and move it
        for step, bbox in enumerate((
            [110, 80, 190, 160],    # entering
            [160, 120, 250, 210],   # stationary / partial cover
            [200, 140, 290, 230],   # moving
            [250, 160, 330, 250],   # leaving
        )):
            f_basket = base.copy()
            x1, y1, x2, y2 = bbox
            f_basket[y1:y2, x1:x2] = (50, 180, 50)
            snapshot_before = f_basket.copy()
            res = obs.observe_camera_frame(
                cam_id,
                f_basket,
                zs,
                at=t0 + timedelta(seconds=idx * 100 + 10 + step * 1.1),
                exclude_bboxes=[bbox],
            )
            # Original frame must NEVER be mutated
            assert np.array_equal(f_basket, snapshot_before)
            assert res == {}

        # 3. Crane hook/arm crossing briefly (2 frames) -> no false state transition
        for step in range(2):
            f_crane = base.copy()
            cv2.line(f_crane, (100, 120 + step * 40), (340, 120 + step * 40), (30, 30, 30), 8)
            res = obs.observe_camera_frame(cam_id, f_crane, zs, at=t0 + timedelta(seconds=idx * 100 + 25 + step * 1.1))
            assert res == {}

        # 4. Basket fully obscuring ROI (>70% covered) -> VISUAL_UNCERTAIN
        full_bbox = [105, 65, 335, 295]
        raw_state, _, cues = classify_water_roi(base_copy, z, exclude_bboxes=[full_bbox])
        assert raw_state == "VISUAL_UNCERTAIN"
        assert cues["reason"] == "basket_obscures_roi"

    with session_scope() as db:
        st = {s["zone_id"]: s for s in get_water_status(db)}
        for _, zid in tanks:
            assert st[zid]["state"] == "WATER_FILLED"
