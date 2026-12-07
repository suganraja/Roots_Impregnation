from app.zones.geometry import Zone, ZoneSet


def test_fraction_inside_polygon():
    z = Zone("Z1", "VIP", "", 1, "#fff", [[100, 100], [300, 100], [300, 300], [100, 300]], 1000, 1000)
    assert z.fraction_inside((150, 150, 250, 250), 1000, 1000) == 1.0
    assert z.fraction_inside((0, 0, 50, 50), 1000, 1000) == 0.0
    assert abs(z.fraction_inside((200, 200, 400, 400), 1000, 1000) - 0.25) < 0.01


def test_triangle_not_rectangle():
    z = Zone("Z1", "T", "", 1, "#fff", [[0, 0], [200, 0], [0, 200]], 1000, 1000)
    f = z.fraction_inside((0, 0, 200, 200), 1000, 1000)
    assert 0.45 < f < 0.55


def test_rescale_to_other_resolution():
    z = Zone("Z1", "V", "", 1, "#fff", [[100, 100], [300, 100], [300, 300], [100, 300]], 1000, 1000)
    assert z.fraction_inside((300, 300, 600, 600), 2000, 2000) == 1.0


def test_zone_order_and_best_zone():
    zs = ZoneSet([Zone("Z2", "b", "", 2, "#fff", [[500, 0], [900, 0], [900, 400], [500, 400]], 1000, 500),
                  Zone("Z1", "a", "", 1, "#fff", [[0, 0], [400, 0], [400, 400], [0, 400]], 1000, 500)])
    assert zs.order == ["Z1", "Z2"]
    assert zs.best_zone((100, 100, 200, 200), 1000, 500)[0] == "Z1"
    assert zs.best_zone((420, 100, 480, 200), 1000, 500) == (None, 0.0)
