import shutil

import pytest
from media_support import example, generate

from src.media_cli.__main__ import main
from src.media_cli.workspace import begin_bundle, publish_bundle


@pytest.fixture(scope="session")
def prepared(tmp_path_factory):
    folder = tmp_path_factory.mktemp("workspace")
    root = folder / "work"
    path = generate(folder / "test.mp4")
    for args in (["fetch", str(path)], ["transcribe"], ["vision", "--ocr", "none"]):
        assert main([*args, "--offline", "-w", str(root)]) == 0
    publish_bundle(root, begin_bundle(root), example(root))
    return root


@pytest.fixture
def work(tmp_path, prepared):
    return shutil.copytree(prepared, tmp_path / "copy")
