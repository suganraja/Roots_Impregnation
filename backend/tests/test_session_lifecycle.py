import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

from app.detection.pipeline import AnalysisSession, SessionRegistry
from app.services.global_live_runtime import CameraWorker


def test_registry_atomically_rejects_overlapping_camera_sessions():
    registry = SessionRegistry()
    sessions = [
        SimpleNamespace(id=f"session-{index}", camera_id="CAM-01", state="CREATED")
        for index in range(2)
    ]
    barrier = threading.Barrier(2)

    def register(session):
        barrier.wait()
        return registry.add_if_camera_available(session)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(register, sessions))

    assert sorted(results) == [False, True]
    assert len(registry.active_for_camera("CAM-01")) == 1
    active_session = registry.active_for_camera("CAM-01")[0]
    assert registry.remove(active_session.id) is active_session
    assert registry.active_for_camera("CAM-01") == []


def test_registry_rejects_session_whose_worker_is_alive_after_terminal_state():
    class Worker:
        def is_alive(self):
            return True

    registry = SessionRegistry()
    existing = SimpleNamespace(
        id="completed-but-alive",
        camera_id="CAM-01",
        kind="video",
        state="COMPLETED",
        _thread=Worker(),
    )
    replacement = SimpleNamespace(
        id="replacement",
        camera_id="CAM-01",
        kind="video",
        state="CREATED",
    )
    registry.add(existing)

    assert registry.add_if_camera_available(replacement) is False
    assert registry.active_for_camera("CAM-01") == [existing]


def test_stop_and_wait_reports_whether_worker_terminated():
    class Worker:
        def __init__(self, alive):
            self.alive = alive

        def is_alive(self):
            return self.alive

        def join(self, timeout):
            return None

    def session_with_worker(alive):
        session = AnalysisSession.__new__(AnalysisSession)
        session._stop = threading.Event()
        session._run = threading.Event()
        session._thread = Worker(alive)
        return session

    assert session_with_worker(True).stop_and_wait(timeout=0) is False
    assert session_with_worker(False).stop_and_wait(timeout=0) is True


def test_global_live_worker_does_not_replace_a_thread_that_is_still_running():
    class Worker:
        def is_alive(self):
            return True

        def join(self, timeout):
            return None

    camera_worker = CameraWorker("CAM-01")
    camera_worker._thread = Worker()

    assert camera_worker.start() is False
    assert camera_worker.stop(timeout=0) is False
