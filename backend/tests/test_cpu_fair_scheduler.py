import threading
import time

from app.detection.detector import _FairInferLock


def test_fair_infer_lock_serves_five_cameras_without_starvation():
    lock = _FairInferLock()
    counts = {f"CAM-{i:02d}": 0 for i in range(1, 6)}
    stop = threading.Event()
    guard = threading.Lock()

    def worker(cam_id: str):
        while not stop.is_set():
            with lock:
                time.sleep(0.01)
                with guard:
                    counts[cam_id] += 1

    threads = [threading.Thread(target=worker, args=(cid,)) for cid in counts]
    for t in threads:
        t.start()
    time.sleep(0.45)
    stop.set()
    for t in threads:
        t.join(timeout=2.0)

    vals = list(counts.values())
    assert min(vals) >= 4
    assert max(vals) - min(vals) <= 2
