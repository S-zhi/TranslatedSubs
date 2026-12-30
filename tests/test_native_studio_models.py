"""Exercise native JSON decoding against the desktop and task response contracts."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(shutil.which("swiftc") is None, reason="Swift compiler unavailable")
def test_studio_response_decoding(tmp_path):
    root = Path(__file__).resolve().parents[1]
    sources = root / "desktop/macos/Sources"
    model = sources / "TranslateSub/StudioModels.swift"
    fixtures = {
        "status": {
            "version": "1.0.0", "ready": True, "active_tasks": 1,
            "models": {
                "state": "ready", "ready": True, "error": None,
                "models": [{
                    "id": "local:base.en", "name": "英文转写", "status": "ready",
                    "phase": "ready", "downloaded_bytes": 42, "total_bytes": None,
                    "error": None, "revision": "abc",
                }, {
                    "id": "local-opus-en-zh", "name": "英译中", "status": "not_installed",
                    "phase": "not_installed", "downloaded_bytes": None, "total_bytes": None,
                    "error": None, "revision": None,
                }],
            },
        },
        "task": {
            "id": "abc123", "title": None, "url": "/tmp/video.mp4",
            "sourceType": "file", "status": "SUCCESS", "progress": 100,
            "currentStep": None, "error": None, "createdAt": 1700000000000,
            "updatedAt": 1700000000000, "resourceStatus": "AVAILABLE",
            "mode": "bilingual", "burn": "hard", "needSubtitle": True,
        },
        "update": {
            "state": "available", "current_version": "1.0.0", "latest_version": "1.1.0",
            "release_notes": None, "download_url": "https://example.com/app.dmg", "error": None,
        },
    }
    fixture = tmp_path / "fixture.json"
    fixture.write_text(json.dumps(fixtures), encoding="utf-8")
    main = tmp_path / "main.swift"
    main.write_text("""
import Foundation
struct Fixture: Decodable {
    let status: StudioStatus
    let task: StudioTask
    let update: StudioUpdate
}
let data = try Data(contentsOf: URL(fileURLWithPath: CommandLine.arguments[1]))
let fixture = try JSONDecoder().decode(Fixture.self, from: data)
precondition(fixture.status.activeTasks == 1 && fixture.status.models.models[0].downloadedBytes == 42)
precondition(fixture.status.models.models[1].downloadedBytes == 0)
precondition(fixture.task.needSubtitle)
precondition(fixture.task.isAvailable && !fixture.task.canCancel && fixture.task.displayTitle == "video.mp4")
precondition(fixture.task.createdDate.timeIntervalSince1970 == 1700000000)
precondition(fixture.update.version == "1.1.0" && fixture.update.downloadURL?.scheme == "https")
""", encoding="utf-8")
    executable = tmp_path / "check"
    core = tmp_path / "DesktopCore.o"
    subprocess.run([
        "swiftc", "-parse-as-library", "-module-name", "DesktopCore",
        "-emit-module", "-emit-module-path", tmp_path / "DesktopCore.swiftmodule",
        "-emit-object", sources / "DesktopCore/SubtitleOperation.swift", "-o", core,
    ], check=True)
    subprocess.run([
        "swiftc", "-I", tmp_path, model, main, core, "-o", executable,
    ], check=True)
    subprocess.run([str(executable), str(fixture)], check=True)
