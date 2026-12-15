"""Real model + real sample video checks (skipped if the video is not present)."""
import os
import cv2
import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
VIDEO = os.environ.get("RCPL_SAMPLE_VIDEO", os.path.join(PROJECT_ROOT, "sample_data", "sample_clip.mp4"))
needs_video = pytest.mark.skipif(not os.path.exists(VIDEO), reason="sample video not present")


def test_model_loads_once_and_has_expected_classes():
    from app.detection.detector import CLASS_IDS, EXPECTED_CLASSES, get_model
    m = get_model()
    assert get_model() is m
    assert m.names == {0: "loaded_basket", 1: "empty_basket"}
    assert set(EXPECTED_CLASSES.values()) == {"loaded_basket", "unloaded_basket"}
    assert set(CLASS_IDS) == {"loaded_basket", "unloaded_basket"}
    assert all(CLASS_IDS[name] in EXPECTED_CLASSES for name in CLASS_IDS)
    assert "crane_hook" not in {str(name).lower() for name in m.names.values()}


def test_bounding_box_validation_rejects_invalid_and_clips_valid_boxes():
    from app.detection.detector import valid_bbox

    assert valid_bbox((-20, -10, 50, 80), 640, 480) == (0.0, 0.0, 50.0, 80.0)
    assert valid_bbox((100, 100, 100, 200), 640, 480) is None
    assert valid_bbox((10, 20, float("nan"), 80), 640, 480) is None


def _frame(t):
    cap = cv2.VideoCapture(VIDEO); cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000); ok, f = cap.read(); cap.release()
    assert ok
    return f


@needs_video
def test_loaded_basket_detected_on_real_frame():
    from app.detection.detector import CLASS_IDS, Detector
    b = Detector().detect(_frame(1.0), 0.35, 0.5)
    assert CLASS_IDS["loaded_basket"] in [int(c) for c in b.cls]


@needs_video
def test_unloaded_basket_detected_on_real_frame():
    from app.detection.detector import CLASS_IDS, Detector
    classes = {int(c) for c in Detector().detect(_frame(26.0), 0.35, 0.5).cls}
    assert CLASS_IDS["unloaded_basket"] in classes
