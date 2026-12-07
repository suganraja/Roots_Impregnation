"""Polygon zones and bounding-box/zone geometry."""
from __future__ import annotations
from dataclasses import dataclass, field
import numpy as np
import cv2


@dataclass
class Zone:
    zone_id: str
    name: str
    process: str
    seq: int
    color: str
    points: list            # [[x, y], ...] in pixels of (frame_width, frame_height)
    frame_width: int
    frame_height: int
    _mask: np.ndarray | None = field(default=None, repr=False)
    _mask_size: tuple | None = field(default=None, repr=False)

    def poly_for(self, width: int, height: int) -> np.ndarray:
        sx = width / self.frame_width
        sy = height / self.frame_height
        return np.array([[p[0] * sx, p[1] * sy] for p in self.points], dtype=np.float32)

    def mask(self, width: int, height: int) -> np.ndarray:
        if self._mask is None or self._mask_size != (width, height):
            m = np.zeros((height, width), dtype=np.uint8)
            cv2.fillPoly(m, [self.poly_for(width, height).astype(np.int32)], 1)
            self._mask, self._mask_size = m, (width, height)
        return self._mask

    def fraction_inside(self, bbox, width: int, height: int) -> float:
        """Share of the bbox area that lies inside the polygon (0..1)."""
        x1, y1, x2, y2 = bbox
        x1, y1 = max(0, int(round(x1))), max(0, int(round(y1)))
        x2, y2 = min(width, int(round(x2))), min(height, int(round(y2)))
        full = max(1.0, (bbox[2] - bbox[0]) * (bbox[3] - bbox[1]))
        if x2 <= x1 or y2 <= y1 or len(self.points) < 3:
            return 0.0
        inside = float(self.mask(width, height)[y1:y2, x1:x2].sum())
        return min(1.0, inside / full)

    def centroid(self, width: int, height: int):
        p = self.poly_for(width, height)
        return float(p[:, 0].mean()), float(p[:, 1].mean())


class ZoneSet:
    def __init__(self, zones: list[Zone]):
        self.zones = sorted([z for z in zones if len(z.points) >= 3], key=lambda z: z.seq)
        self.by_id = {z.zone_id: z for z in self.zones}

    @property
    def order(self) -> list[str]:
        return [z.zone_id for z in self.zones]

    def best_zone(self, bbox, width: int, height: int):
        """(zone_id, fraction) of the zone holding the largest share of the box, or (None, 0)."""
        best, frac = None, 0.0
        for z in self.zones:
            f = z.fraction_inside(bbox, width, height)
            if f > frac:
                best, frac = z.zone_id, f
        return best, frac

    def to_dict(self):
        return [dict(zone_id=z.zone_id, name=z.name, process=z.process, seq=z.seq, color=z.color,
                     points=z.points, frame_width=z.frame_width, frame_height=z.frame_height)
                for z in self.zones]
