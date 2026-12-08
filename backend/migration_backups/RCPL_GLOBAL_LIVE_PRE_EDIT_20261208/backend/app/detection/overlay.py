"""Draws zones, boxes, tracking IDs, batch IDs and live timers onto a frame (OpenCV, ASCII text only)."""
from __future__ import annotations
import cv2
import numpy as np

CLASS_COLORS = {"crane_hook": (0, 215, 255), "empty_basket": (255, 200, 0), "loaded_basket": (0, 220, 0)}


def hex_bgr(h: str):
    h = h.lstrip("#")
    return int(h[4:6], 16), int(h[2:4], 16), int(h[0:2], 16)


def fmt(sec):
    if sec is None:
        return "--:--:--"
    sec = int(max(0, sec))
    return f"{sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


def _label(img, text, x, y, color, scale=0.55):
    (tw, th), bl = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, scale, 1)
    y = max(th + 4, y)
    cv2.rectangle(img, (x, y - th - 4), (x + tw + 6, y + bl - 2), color, -1)
    cv2.putText(img, text, (x + 3, y - 3), cv2.FONT_HERSHEY_SIMPLEX, scale, (255, 255, 255), 1, cv2.LINE_AA)


def draw(frame: np.ndarray, zone_set, dets: list[dict], batch_by_track: dict, snapshot: list[dict], names: dict,
         status_text: str = "") -> np.ndarray:
    h, w = frame.shape[:2]
    out = frame.copy()
    layer = frame.copy()
    for z in zone_set.zones:
        poly = z.poly_for(w, h).astype(np.int32)
        cv2.fillPoly(layer, [poly], hex_bgr(z.color))
    out = cv2.addWeighted(layer, 0.22, out, 0.78, 0)
    for z in zone_set.zones:
        poly = z.poly_for(w, h).astype(np.int32)
        cv2.polylines(out, [poly], True, hex_bgr(z.color), 3, cv2.LINE_AA)
        cx, cy = poly[:, 0].min(), poly[:, 1].min()
        _label(out, f"{z.zone_id} {z.name}", int(cx), int(cy) - 4, hex_bgr(z.color), 0.6)
    snap = {s["basket_id"]: s for s in snapshot}
    for d in dets:
        name = names.get(d["cls"], str(d["cls"]))
        x1, y1, x2, y2 = [int(v) for v in d["bbox"]]
        col = CLASS_COLORS.get(name, (200, 200, 200))
        cv2.rectangle(out, (x1, y1), (x2, y2), col, 2)
        _label(out, f"{name} {d['conf']:.2f} #{d['track_id']}", x1, y1, col, 0.5)
        b = batch_by_track.get(d["track_id"])
        if b and b in snap:
            s = snap[b]
            zt = f"{s['zone']} {fmt(s['zone_elapsed_s'])}" if s["zone"] else "between zones"
            _label(out, f"{s['batch_id']} / {b}", x1, y2 + 18, (140, 60, 20), 0.55)
            _label(out, f"{zt} | total {fmt(s['total_elapsed_s'])}", x1, y2 + 42, (140, 60, 20), 0.5)
    # hidden batches: show a small panel so the operator sees timers keep running
    y = 30
    for s in snapshot:
        if s["finished"]:
            continue
        txt = f"{s['basket_id']} {s['zone'] or '-'} {fmt(s['zone_elapsed_s'])} tot {fmt(s['total_elapsed_s'])}" + (" (hidden)" if s["hidden"] else "")
        _label(out, txt, w - 560, y, (60, 60, 60), 0.5)
        y += 26
    if status_text:
        _label(out, status_text, 10, h - 12, (0, 0, 160), 0.6)
    return out
