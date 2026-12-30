"""Build RCPL_Complete_Detection_System.zip safely with manifests, SHA-256 hashes, and verification.

Strictly excludes:
- .env / secrets / keys
- Production databases (*.db, *.db-wal, *.db-shm, *.sqlite*)
- Evidence photographs & user data
- Raw training datasets
- .venv, node_modules, __pycache__, .git, dist, cache folders

Usage (from project root or backend\\ via cmd.exe):
    backend\\.venv\\Scripts\\python.exe backend\\scripts\\export_detection_system_zip.py
"""
from __future__ import annotations

import hashlib
import json
import sys
import zipfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ZIP_PATH = PROJECT_ROOT / "RCPL_Complete_Detection_System.zip"
REPORT_PATH = PROJECT_ROOT / "DETECTION_ARCHITECTURE_REPORT.md"

INCLUDE_FILES = [
    # Detection core
    "backend/app/detection/__init__.py",
    "backend/app/detection/detector.py",
    "backend/app/detection/pipeline.py",
    "backend/app/detection/overlay.py",
    # Tracking & association
    "backend/app/tracking/__init__.py",
    "backend/app/tracking/association.py",
    # Zones & process rules
    "backend/app/zones/__init__.py",
    "backend/app/zones/geometry.py",
    "backend/app/zones/store.py",
    "backend/app/events/__init__.py",
    "backend/app/events/engine.py",
    # Runtime, camera streaming, coordination, water observer, evidence capture
    "backend/app/services/camera_stream.py",
    "backend/app/services/global_live_runtime.py",
    "backend/app/services/global_live_coordinator.py",
    "backend/app/services/process_rules.py",
    "backend/app/services/zone_config_service.py",
    "backend/app/services/tank_water_observer.py",
    "backend/app/services/water_monitoring_service.py",
    "backend/app/services/evidence_capture_service.py",
    # Persistence & config
    "backend/app/batch_manager/global_live_persistence.py",
    "backend/app/batch_manager/global_live_ids.py",
    "backend/app/database/global_live_models.py",
    "backend/app/core/config.py",
    "backend/app/main.py",
    # APIs
    "backend/app/api/global_live.py",
    "backend/app/api/global_live_runtime.py",
    "backend/app/api/cameras.py",
    "backend/app/api/sessions.py",
    "backend/app/api/evidence.py",
    # Frontend detection & streaming UI
    "frontend/src/StreamImg.jsx",
    "frontend/src/components/GlobalLiveDashboard.jsx",
    "frontend/src/components/globalLiveReport.js",
    "frontend/src/components/LiveZoneOverlay.jsx",
    "frontend/src/pages/CameraManagement.jsx",
    "frontend/src/pages/CameraManagement.css",
    # Tests
    "backend/tests/test_detector_3class.py",
    "backend/tests/test_global_live_report_format.py",
    "backend/tests/test_global_live_10col_contract.py",
    "backend/tests/test_global_live_coordinator.py",
    "backend/tests/test_global_live_runtime_pipeline.py",
    "backend/tests/test_basket_lifecycle_complete.py",
    "backend/tests/test_video_identity_regression.py",
    "backend/tests/test_process_rules.py",
    "backend/tests/test_phase2_gaps.py",
    "backend/tests/test_zone_config_history.py",
    "backend/tests/test_water_observer_decoupling.py",
    "backend/tests/test_evidence_pipeline.py",
    "backend/tests/test_basket_detail_api.py",
    "backend/tests/validate_five_cameras_offline.py",
    "backend/tests/test_validate_five_cameras_offline.py",
    # Model weights
    "backend/models/best.pt",
]

FORBIDDEN_SUBSTRINGS = (".env", ".db", ".sqlite", "-wal", "-shm", "node_modules", ".venv", "__pycache__")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _is_forbidden(rel: str) -> bool:
    low = rel.lower().replace("\\", "/")
    name = Path(low).name
    if name == ".env" or name.endswith(".env"):
        return True
    return any(tok in low for tok in FORBIDDEN_SUBSTRINGS if tok != ".env")


def main() -> int:
    if ZIP_PATH.exists():
        print(json.dumps({"status": "STOPPED", "reason": f"ZIP already exists; refusing to overwrite: {ZIP_PATH}"}, indent=2))
        return 2

    included: list[tuple[str, Path, str]] = []
    missing: list[str] = []
    for rel in INCLUDE_FILES:
        if _is_forbidden(rel):
            continue
        src = PROJECT_ROOT / rel
        if src.is_file():
            included.append((rel, src, _sha256(src)))
        else:
            missing.append(rel)

    manifest_lines = [
        "# RCPL Detection System File Manifest",
        "",
        f"Project Root: `{PROJECT_ROOT}`",
        f"Included Files: `{len(included)}`",
        "",
        "| Archive Path | Original Path | Size (bytes) |",
        "|---|---|---:|",
    ]
    sha_lines: list[str] = []
    for rel, src, digest in included:
        arc = f"detection_source/{rel}"
        manifest_lines.append(f"| `{arc}` | `{src}` | {src.stat().st_size} |")
        sha_lines.append(f"{digest}  {arc}")

    if missing:
        manifest_lines.extend(["", "## Missing / Not Found Files", ""])
        for rel in missing:
            manifest_lines.append(f"- `{rel}`")

    report_text = REPORT_PATH.read_text(encoding="utf-8") if REPORT_PATH.is_file() else "# Detection Architecture Report\n"

    with zipfile.ZipFile(ZIP_PATH, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel, src, _ in included:
            zf.write(src, arcname=f"detection_source/{rel}")
        zf.writestr("DETECTION_FILE_MANIFEST.md", "\n".join(manifest_lines) + "\n")
        zf.writestr("DETECTION_ARCHITECTURE_REPORT.md", report_text)
        zf.writestr("SHA256_MANIFEST.txt", "\n".join(sha_lines) + "\n")

    # Verify ZIP integrity & forbidden-file exclusion
    with zipfile.ZipFile(ZIP_PATH, mode="r") as zf:
        bad = zf.testzip()
        names = zf.namelist()
        forbidden_hits = [n for n in names if _is_forbidden(n)]

    result = {
        "status": "PASSED" if (bad is None and not forbidden_hits) else "FAILED",
        "zip_path": str(ZIP_PATH),
        "zip_size_bytes": ZIP_PATH.stat().st_size,
        "total_archive_entries": len(names),
        "included_source_files": len(included),
        "missing_files": missing,
        "zip_crc_error": bad,
        "forbidden_hits": forbidden_hits,
    }
    print(json.dumps(result, indent=2))
    return 0 if result["status"] == "PASSED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
