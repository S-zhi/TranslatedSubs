import json
import os
import shutil
import subprocess
import sys

from full_frame_support import FIX, SKILL
import pytest

pytest_plugins=["media_fixtures"]


def test_frontmatter_is_portable():
    _,yaml,body=(SKILL/"SKILL.md").read_text().split("---",2)
    fields=dict(line.split(": ",1) for line in yaml.strip().splitlines())
    assert fields.keys()=={"name","description"}
    assert fields["name"]==SKILL.name and "HTML" in fields["description"]
    assert all(f"\n{i}. " in body for i in range(1,13))


def test_no_private_demo_paths():
    files=[p for p in SKILL.rglob("*") if p.is_file() and "__pycache__" not in p.parts]
    assert len(files)==15
    for path in files:
        assert path.suffix in {".py",".md"}
        assert not any(s in path.read_text() for s in ("/workspace/", "/Users/","/home/",".venv","$58,000","$57,000"))


def test_installed_directory_is_self_contained(tmp_path,work):
    scripts=shutil.copytree(SKILL,tmp_path/"installed"/SKILL.name)/"scripts"
    def run(script,*args):
        return json.loads(subprocess.check_output([sys.executable,scripts/script,*args],cwd=tmp_path,
            env=dict(os.environ,PYTHONPATH=str(SKILL.parents[1]))))
    assert run("preflight.py","--native-vision")["vision"]=="native"
    snapshot=tmp_path/"snapshot"
    snapshot.write_text(json.dumps(run("assemble_bundle.py","-w",work,"--begin")))
    run("assemble_bundle.py","-w",work,"--snapshot",snapshot,"--review",FIX/"frames_only.json")
    assert run("check_coverage.py","-w",work,"--render")["render"]["confirmation_token"]


def test_no_media_cli_reports_actionable_error(tmp_path):
    result=subprocess.run([sys.executable,"-S",SKILL/"scripts/preflight.py","--native-vision"],cwd=tmp_path,
                          env=dict(os.environ,PYTHONPATH=""),capture_output=True,text=True)
    assert result.returncode and "#609" in result.stderr


@pytest.mark.parametrize("args,reason", [([], "image-capable"),(["--provider"],"FFT_PROTOCOL"),(["--native-vision","--model","absent"],"model directory")])
def test_missing_multimodal_capability_stops(args,reason,monkeypatch):
    import preflight
    monkeypatch.delenv("FFT_PROTOCOL",raising=False)
    with pytest.raises(ValueError,match=reason):
        preflight.preflight("--native-vision" in args,"--provider" in args,SKILL/"absent" if "--model" in args else None)
