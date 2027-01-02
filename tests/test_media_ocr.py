from media_support import call, read

from src.media_cli.vision import macos_backend, ocr

pytest_plugins = ["media_fixtures"]


def test_rapidocr_coordinates_are_percent_xywh():
    assert ocr.normalize([[-2, 10], [50, 10], [50, 20], [-2, 20]], 100, 50)[1] == [
        0,
        20,
        50,
        20,
    ]


def test_macos_bottom_left_conversion():
    assert ocr.normalize(
        macos_backend.quad(((0.1, 0.2), (0.3, 0.4)), 640, 360), 640, 360
    )[1] == [10, 40, 30, 40]


def test_auto_fallback_and_require_ocr(work, capsys, monkeypatch):
    def missing():
        raise ImportError

    monkeypatch.setattr(ocr, "RapidBackend", missing)
    monkeypatch.setattr(ocr, "VisionBackend", missing)
    assert call(capsys, work, "vision")["status"] == "degraded"
    assert read(work / "vision_candidates.json")["reason"] == "ocr_unavailable"
    call(capsys, work, "vision", "--require-ocr", code=4)


def test_inference_error(work, monkeypatch, capsys):
    class Engine:
        def recognize(self, *_):
            raise RuntimeError

    monkeypatch.setattr(ocr, "RapidBackend", Engine)
    call(capsys, work, "vision", "--ocr", "rapidocr", code=7)
    assert read(work / "manifest.json")["stages"]["vision"]["status"] == "failed"
