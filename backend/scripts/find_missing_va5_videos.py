r"""Read-only search script to locate the five missing CCTV videos for session VA5-9BABFDA47A.

- Never moves, copies, modifies, or deletes any file or database record.
- Searches by exact stored filename and exact expected byte size.

Usage (Windows CMD):
    cd /d C:\Users\pc\Documents\RCPL-ROOTS\Roots_Impregnation\backend
    .venv\Scripts\python.exe scripts\find_missing_va5_videos.py
"""
from __future__ import annotations

from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings

EXPECTED = {
    "CAM-01": ("CAM-01_c47ee12c.mp4", 59856172),
    "CAM-02": ("CAM-02_9a50ef94.mp4", 485946339),
    "CAM-03": ("CAM-03_9e435806.mp4", 498203868),
    "CAM-04": ("CAM-04_ef11ee13.mp4", 599904695),
    "CAM-05": ("CAM-05_49948682.mp4", 346389589),
}


def main() -> int:
    data_dir = Path(get_settings().data_dir).resolve()
    roots = []
    for cand in (
        data_dir,
        BACKEND_DIR / "data",
        Path(r"C:\Users\pc\Documents\ROOTS\Roots_Impregnation\backend\data"),
    ):
        if cand.is_dir() and cand.resolve() not in roots:
            roots.append(cand.resolve())

    print("=== SEARCH ROOTS ===")
    for r in roots:
        print(f"  {r}")

    print("\n=== VA5_UPLOADS CONTENTS ===")
    for r in roots:
        vu = r / "va5_uploads"
        if vu.is_dir():
            for p in sorted(vu.rglob("*")):
                if p.is_file():
                    print(f"  {p.relative_to(vu)}  ({p.stat().st_size} bytes)")

    expected_names = {name.lower(): cam for cam, (name, _) in EXPECTED.items()}
    expected_sizes = {sz: cam for cam, (_, sz) in EXPECTED.items()}

    found: dict[str, list[Path]] = {cam: [] for cam in EXPECTED}
    for r in roots:
        for p in r.rglob("*"):
            if not p.is_file():
                continue
            try:
                sz = p.stat().st_size
            except OSError:
                continue
            cam_by_name = expected_names.get(p.name.lower())
            cam_by_size = expected_sizes.get(sz)
            for cam in {cam_by_name, cam_by_size}:
                if cam and p not in found[cam]:
                    found[cam].append(p)

    print("\n=== RECOVERY MATCH SUMMARY ===")
    for cam, (ename, esz) in EXPECTED.items():
        hits = found[cam]
        print(f"\n[{cam}] expected={ename} ({esz:,} bytes)")
        if not hits:
            print("  NOT FOUND in searched roots -> requires re-upload")
        else:
            for h in hits:
                hsz = h.stat().st_size
                tag = "EXACT_SIZE_MATCH" if hsz == esz else "NAME_MATCH_DIFF_SIZE"
                print(f"  [{tag}] {h} ({hsz:,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
