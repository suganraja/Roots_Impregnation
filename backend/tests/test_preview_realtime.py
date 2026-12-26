"""Preview loop camera speed-ku eedaa frames padikkudha nu check pannra test."""
import time

import numpy as np

from app.services.camera_stream import CameraStreamSession


# --- Fake camera: 25 FPS-la frame tharum, nija RTSP maadhiri read() block aagum ---
class FakeCamera:
    def __init__(self):
        self.start = time.monotonic()
        self.count = 0

    def read(self):
        self.count += 1
        # Adutha frame varum varaikkum wait
        time.sleep(max(0.0, self.start + self.count / 25 - time.monotonic()))
        return True, np.zeros((360, 640, 3), dtype=np.uint8)

    def release(self):
        pass


# --- 2 second-la sumaar 50 frames padikkanum (backlog serakoodadhu) ---
def test_capture_keeps_up_with_camera():
    camera = FakeCamera()
    session = CameraStreamSession("CAM-01", source_loader=lambda _: "x", capture_factory=lambda _: camera)
    session.acquire()
    time.sleep(2)
    read = camera.count
    session.stop()
    print("frames read in 2s:", read)
    assert read >= 45
