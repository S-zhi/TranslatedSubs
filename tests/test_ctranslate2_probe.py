import builtins
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.core import ffmpeg_utils, transcriber


@pytest.mark.parametrize(
    "driver, rocm_path, count, expected",
    [
        (False, None, None, False),
        (True, None, 0, False),
        (True, None, 2, True),
        (False, "/dev/kfd", 1, True),
        (False, "/sys/class/kfd/kfd", 1, True),
    ],
)
def test_cold_ctranslate2_probe(monkeypatch, driver, rocm_path, count, expected):
    monkeypatch.delitem(sys.modules, "ctranslate2", raising=False)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(ffmpeg_utils, "cuda_driver_available", lambda: driver)
    monkeypatch.setattr(Path, "exists", lambda path: path.as_posix() == rocm_path)
    original_import = builtins.__import__
    getter = Mock(return_value=count)

    def fake_import(name, *args, **kwargs):
        if name == "ctranslate2":
            if count is None:
                pytest.fail("CPU-only probe attempted to import ctranslate2")
            return SimpleNamespace(get_cuda_device_count=getter)
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    assert transcriber._probe_ctranslate2_cuda() is expected
    if count is not None:
        getter.assert_called_once_with()


def test_loaded_ctranslate2_skips_driver_check(monkeypatch):
    driver = Mock(return_value=False)
    monkeypatch.setattr(ffmpeg_utils, "cuda_driver_available", driver)
    module = SimpleNamespace(get_cuda_device_count=lambda: 1)
    monkeypatch.setitem(sys.modules, "ctranslate2", module)

    assert transcriber._probe_ctranslate2_cuda() is True
    driver.assert_not_called()
