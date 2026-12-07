"""End-to-end run on the REAL sample CCTV video through the real HTTP API (upload -> zones -> analysis -> export).
Usage:  uv run tests/e2e_sample_video.py <video.mp4> <outdir>
Zones come from sample_data/zones_sample_CAM-01.json (approximate test fixture)."""
import json, os, sys, time, tempfile
video, outdir = sys.argv[1], sys.argv[2]
os.makedirs(outdir, exist_ok=True)
tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{tmp}/e2e.db"
os.environ["DATA_DIR"] = tmp
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "backend"))
from fastapi.testclient import TestClient
from app.main import app

with TestClient(app) as c:
    print("health", c.get("/api/health").json())
    size = os.path.getsize(video)
    up = c.post("/api/uploads/init", json={"filename": os.path.basename(video), "size": size}).json()
    cs = 8 * 1024 * 1024; off = 0
    with open(video, "rb") as f:
        while True:
            b = f.read(cs)
            if not b: break
            r = c.put(f"/api/uploads/{up['upload_id']}/chunk", params={"offset": off}, content=b)
            assert r.status_code == 200, r.text
            off = r.json()["received"]
    print("upload complete", c.post(f"/api/uploads/{up['upload_id']}/complete").json())
    fx = json.load(open(os.path.join(ROOT, "sample_data", "zones_sample_CAM-01.json")))
    r = c.put("/api/cameras/CAM-01/zones", json=dict(frame_width=fx["frame_width"], frame_height=fx["frame_height"], zones=fx["zones"]))
    assert r.status_code == 200, r.text
    s = c.post("/api/sessions", json=dict(kind="video", camera_id="CAM-01", upload_id=up["upload_id"], recorded_at="2026-11-18T15:37:14")).json()
    sid = s["id"]; t0 = time.time()
    while True:
        i = c.get(f"/api/sessions/{sid}").json()
        print(f"{i['state']:10s} {i['progress']*100:5.1f}%  frames={i['frames_analysed']}  pos={i['video_pos_s']}s", flush=True)
        if i["state"] in ("COMPLETED", "FAILED", "STOPPED"): break
        time.sleep(10)
    print("elapsed", round(time.time() - t0), "s; error:", i["error"])
    print("batches:", c.get("/api/batches").json())
    print("anomalies:", json.dumps(c.get("/api/anomalies").json(), indent=1))
    print("stats:", c.get("/api/stats").json())
    out = c.get(f"/api/sessions/{sid}/output")
    if out.status_code == 200:
        open(os.path.join(outdir, "annotated_sample.mp4"), "wb").write(out.content)
    x = c.get("/api/export/excel"); open(os.path.join(outdir, "report.xlsx"), "wb").write(x.content)
    fr = c.get(f"/api/sessions/{sid}/frame.jpg")
    if fr.status_code == 200: open(os.path.join(outdir, "last_frame.jpg"), "wb").write(fr.content)
