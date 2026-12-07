"""Real model + real sample video checks (skipped if the video is not present)."""
import os
import cv2
import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
VIDEO = os.environ.get("RCPL_SAMPLE_VIDEO", os.path.join(PROJECT_ROOT, "sample_data", "sample_clip.mp4"))
needs_video = pytest.mark.skipif(not os.path.exists(VIDEO), reason="sample video not present")


def test_model_loads_once_and_has_expected_classes():
    from app.detection.detector import get_model
    m = get_model()
    assert get_model() is m
    assert {int(k): v for k, v in m.names.items()} == {0: "crane_hook", 1: "empty_basket", 2: "loaded_basket"}


def _frame(t):
    cap = cv2.VideoCapture(VIDEO); cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000); ok, f = cap.read(); cap.release()
    assert ok
    return f


@needs_video
def test_loaded_basket_detected_on_real_frame():
    from app.detection.detector import Detector
    b = Detector().detect(_frame(1.0), 0.35, 0.5)
    assert 2 in [int(c) for c in b.cls]


@needs_video
def test_empty_basket_and_hook_detected_on_real_frame():
    from app.detection.detector import Detector
    classes = {int(c) for c in Detector().detect(_frame(26.0), 0.35, 0.5).cls}
    assert 1 in classes and 0 in classes
