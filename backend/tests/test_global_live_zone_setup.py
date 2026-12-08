"""Global LIVE zone setup: camera-zone mapping, versioned polygon save, ownership, history, overlays."""
import pytest
from fastapi.testclient import TestClient


POLY_4 = [[100, 100], [400, 100], [400, 400], [100, 400]]


@pytest.fixture(scope="module")
def client():
    from app.main import app
    from conftest import make_user
    with TestClient(app) as c:
        make_user("tz_admin", "SUPER_ADMIN")
        make_user("tz_save_admin", "ADMIN")
        make_user("tz_owner_admin", "ADMIN")
        make_user("tz_val_admin", "ADMIN")
        make_user("tz_frame_admin", "ADMIN")
        make_user("tz_rbac_admin", "ADMIN")
        make_user("tz_rbac_user", "USER")
        assert c.post("/api/auth/login", json=dict(username="tz_admin", password="Passw0rd!x")).status_code == 200
        yield c


def _as(client, role):
    """Re-authenticate an existing test client as another role (TestClient keeps one cookie jar)."""
    client.post("/api/auth/logout")
    assert client.post("/api/auth/login", json=dict(username=f"tz_{role}", password="Passw0rd!x")).status_code == 200
    return client


def test_camera_zone_mapping(client):
    rows = client.get("/api/global-live/cameras").json()
    assert len(rows) == 5, rows
    by_id = {r["camera_id"]: r for r in rows}
    assert [z["zone_id"] for z in by_id["CAM-01"]["zones"]] == ["Z1", "Z2"], by_id
    assert [z["zone_id"] for z in by_id["CAM-02"]["zones"]] == ["Z3"]
    assert [z["zone_id"] for z in by_id["CAM-03"]["zones"]] == ["Z4"]
    assert [z["zone_id"] for z in by_id["CAM-04"]["zones"]] == ["Z5"]
    assert [z["zone_id"] for z in by_id["CAM-05"]["zones"]] == ["Z6", "Z7"]

    names = {z["zone_id"]: z["name"] for z in by_id["CAM-01"]["zones"]}
    assert names["Z1"] == "VIP Tank"
    assert names["Z2"] == "Drain Tank 1"
    names5 = {z["zone_id"]: z["name"] for z in by_id["CAM-05"]["zones"]}
    assert names5["Z6"] == "Cold Water 2"
    assert names5["Z7"] == "Hot Water 2"

    assert all(not z["saved"] for r in rows for z in r["zones"])


def test_save_get_clear_zone_config_versioned(client):
    cam, zone = "CAM-01", "Z1"
    _as(client, "save_admin")
    r = client.put("/api/global-live/zones/config", json=dict(
        camera_id=cam, zone_id=zone, name="VIP Tank", process="VIP Process", seq=1,
        color="#3b82f6", points=POLY_4, frame_width=1920, frame_height=1080,
    ))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["saved"] is True
    cfg = body["config"]
    assert cfg["version"] == 1
    assert cfg["frame_width"] == 1920 and cfg["frame_height"] == 1080
    assert cfg["points"] == [[100.0, 100.0], [400.0, 100.0], [400.0, 400.0], [100.0, 400.0]]

    g = client.get(f"/api/global-live/zones/config?camera_id={cam}&zone_id={zone}")
    assert g.status_code == 200
    assert g.json()["config"]["version"] == 1

    r2 = client.put("/api/global-live/zones/config", json=dict(
        camera_id=cam, zone_id=zone, name="VIP Tank", process="VIP Process", seq=1,
        color="#3b82f6", points=[[10, 10], [500, 10], [500, 500], [10, 500]],
        frame_width=1920, frame_height=1080,
    ))
    assert r2.status_code == 200
    assert r2.json()["config"]["version"] == 2

    hist = client.get(f"/api/global-live/zones/{cam}/{zone}/history").json()
    versions = [v["version"] for v in hist["versions"]]
    assert 1 in versions and 2 in versions, versions

    ov = client.get("/api/global-live/overlays").json()["overlays"]
    active = [o for o in ov if o["camera_id"] == cam and o["zone_id"] == zone]
    assert active and active[0]["version"] == 2

    cl = client.post(f"/api/global-live/zones/{cam}/{zone}/clear")
    assert cl.status_code == 200, cl.text
    assert cl.json()["cleared"] is True
    g2 = client.get(f"/api/global-live/zones/config?camera_id={cam}&zone_id={zone}")
    assert g2.json()["config"] is None


def test_zone_ownership_enforced(client):
    _as(client, "owner_admin")
    # Z3 belongs to CAM-02, not CAM-01
    r = client.put("/api/global-live/zones/config", json=dict(
        camera_id="CAM-01", zone_id="Z3", name="Drain Tank 2", process="Draining", seq=3,
        color="#a855f7", points=POLY_4, frame_width=1920, frame_height=1080,
    ))
    assert r.status_code in (400, 403), r.text


def test_polygon_validation(client):
    _as(client, "val_admin")

    r = client.put("/api/global-live/zones/config", json=dict(
        camera_id="CAM-03", zone_id="Z4", name="Cold Water 1", process="Cold Water Washing", seq=4,
        color="#06b6d4", points=[[10, 10], [100, 10]], frame_width=1920, frame_height=1080,
    ))
    assert r.status_code == 400, r.text

    r = client.put("/api/global-live/zones/config", json=dict(
        camera_id="CAM-03", zone_id="Z4", name="Cold Water 1", process="Cold Water Washing", seq=4,
        color="#06b6d4", points=[[10, 10], [2000, 10], [2000, 2000], [10, 2000]],
        frame_width=1920, frame_height=1080,
    ))
    assert r.status_code == 400, r.text

    r = client.put("/api/global-live/zones/config", json=dict(
        camera_id="CAM-03", zone_id="Z4", name="Cold Water 1", process="Cold Water Washing", seq=4,
        color="#06b6d4", points=[[100, 100], [500, 100], [500, 500], [100, 500]],
        frame_width=1920, frame_height=1080,
    ))
    assert r.status_code == 200, r.text
    client.post("/api/global-live/zones/CAM-03/Z4/clear")


def test_zone_config_rbac(client):
    # USER may read
    _as(client, "rbac_user")
    g = client.get("/api/global-live/cameras/CAM-01/zones")
    assert g.status_code == 200
    g = client.get("/api/global-live/overlays")
    assert g.status_code == 200

    r = client.put("/api/global-live/zones/config", json=dict(
        camera_id="CAM-04", zone_id="Z5", name="Hot Water 1", process="Hot Water Washing", seq=5,
        color="#ea580c", points=POLY_4, frame_width=1920, frame_height=1080,
    ))
    assert r.status_code == 403, r.text

    _as(client, "rbac_admin")
    r = client.put("/api/global-live/zones/config", json=dict(
        camera_id="CAM-04", zone_id="Z5", name="Hot Water 1", process="Hot Water Washing", seq=5,
        color="#ea580c", points=POLY_4, frame_width=1920, frame_height=1080,
    ))
    assert r.status_code == 200, r.text
    client.post("/api/global-live/zones/CAM-04/Z5/clear")


def test_live_frame_requires_configuration(client):
    _as(client, "frame_admin")
    r = client.get("/api/global-live/cameras/CAM-05/frame")
    assert r.status_code == 400, r.text
    st = client.get("/api/global-live/cameras/CAM-05/status").json()
    assert st["camera_id"] == "CAM-05"
