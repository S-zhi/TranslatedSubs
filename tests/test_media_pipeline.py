import json

from media_support import cli, example, generate, read

from src.media_cli.fingerprints import sha
from src.media_cli.workspace import begin_bundle, publish_bundle


def test_offline_pipeline_without_workbench(tmp_path):
    root = tmp_path / "new"
    path = generate(tmp_path / "recording.mp4")
    for args in [
        ("fetch", path),
        ("transcribe",),
        ("vision", "--ocr", "none"),
        ("render",),
    ]:
        if args[0] == "render":
            publish_bundle(root, begin_bundle(root), example(root))
        result = cli(*args, "--offline", "--json", "-w", root)
        assert result.returncode == 0 and json.loads(result.stdout)["ok"], result
    for stage in read(root / "manifest.json")["stages"].values():
        for item in stage["artifacts"]:
            assert sha(root / item["path"]) == item["sha256"]
