"""Spec rules: separate VIP IDs, same-colour drain handoff, paired wash routes."""
from datetime import timedelta

from sqlalchemy import select

from app.core.time_utils import utc_now
from app.database.global_live_models import GlobalBasket, GlobalLiveBatch
from app.database.session import session_scope
from app.services.global_live_coordinator import GlobalLiveCoordinator
from app.services.process_rules import auto_route_allows
from tests.test_basket_lifecycle_complete import _clear_all, _confirm_frames, _det, _sig

SAME = _sig(3)                      # ellaa basket-um ore colour
VIP = [300.0, 300.0, 420.0, 420.0]  # VIP tank idam (stacked: rendum inge)
OUT = [20.0, 20.0, 140.0, 140.0]    # zone-ku veliya


def _baskets():
    with session_scope() as db:
        return [(b.basket_id, b.batch_id, b.current_zone) for b in
                db.scalars(select(GlobalBasket).order_by(GlobalBasket.id))]


def _arrive(coord, track, start):
    """Veliya 3 frames, apram VIP-kulla."""
    for i in range(3):
        coord.observe_frame("CAM-01", [_det("s", track, None, start + timedelta(seconds=i), SAME, bbox=OUT)])
    _confirm_frames(coord, "CAM-01", "s", track, "Z1", start + timedelta(seconds=3), SAME, bbox=VIP)


def test_second_same_colour_basket_on_same_spot_gets_its_own_id():
    _clear_all()
    coord, t0 = GlobalLiveCoordinator(), utc_now()
    _arrive(coord, 1, t0)
    _arrive(coord, 2, t0 + timedelta(seconds=10))   # basket 1 ippo theriyala
    rows = _baskets()
    assert len(rows) == 2 and rows[0][0] != rows[1][0] and rows[0][1] == rows[1][1]
    with session_scope() as db:
        assert db.scalars(select(GlobalLiveBatch)).one().status == "FORMED"
    _clear_all()


def test_tracker_id_change_without_arrival_keeps_the_same_id():
    _clear_all()
    coord, t0 = GlobalLiveCoordinator(), utc_now()
    _arrive(coord, 1, t0)
    _confirm_frames(coord, "CAM-01", "s", 9, "Z1", t0 + timedelta(seconds=10), SAME, bbox=VIP)
    assert len(_baskets()) == 1
    _clear_all()


def test_last_in_basket_goes_to_drain_1_even_when_colours_match():
    _clear_all()
    coord, t0 = GlobalLiveCoordinator(), utc_now()
    _arrive(coord, 1, t0)
    _arrive(coord, 2, t0 + timedelta(seconds=10))
    second_id = _baskets()[1][0]
    # Basket 2 VIP-a vittu veliya (basket 1 kulla), apram Drain 1
    _confirm_frames(coord, "CAM-01", "s", 2, None, t0 + timedelta(seconds=20), SAME, bbox=OUT)
    other_colour_reading = _sig(40)                 # camera angle maari colour maarudhu
    _confirm_frames(coord, "CAM-01", "s", 7, "Z2", t0 + timedelta(seconds=30), other_colour_reading)
    zones = {basket_id: zone for basket_id, _, zone in _baskets()}
    assert zones[second_id] == "Z2" and len(zones) == 2
    _clear_all()


def test_wash_routes_are_paired():
    assert auto_route_allows("Z5", {"Z4"}) and auto_route_allows("Z7", {"Z6"})
    assert not auto_route_allows("Z7", {"Z4"}) and not auto_route_allows("Z5", {"Z6"})
    assert not auto_route_allows("Z6", {"Z4"})
