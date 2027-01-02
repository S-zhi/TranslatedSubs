from copy import deepcopy

import pytest
from full_frame_support import assembler,build,coverage,news,reviewed

from src.media_cli.contracts import read,schema
from src.media_cli.errors import MediaError
from src.media_cli.workspace import begin_bundle,locked

pytest_plugins=["media_fixtures"]


def test_bundle_uses_shared_schema(work):
    assembler.publish(work,begin_bundle(work),reviewed())
    validator=pytest.importorskip("jsonschema").Draft202012Validator
    from referencing import Registry,Resource
    common=schema("common")
    registry=Registry().with_resource(common["$id"],Resource.from_contents(common))
    validator.check_schema(common)
    for name in ("manifest","transcript","vision_candidates","bundle"):
        validator.check_schema(schema(name))
        validator(schema(name),registry=registry).validate(read(work/(name+".json")))


@pytest.mark.parametrize("selection,proof,overlay",[("review",True,False),("coverage",False,False),("stable",False,False),("stable",True,True)])
def test_visual_missing_ocr_has_null_raw_text(work,selection,proof,overlay):
    frame=read(work/"vision_candidates.json")["frames"][0]
    review=reviewed()
    review["elements"][0].update(start_ms=0,end_ms=2000,timing_evidence="verified boundaries" if proof else "")
    d=build(work,review,frames=[dict(frame,selection=selection)])
    e=d["elements"][0]
    assert e["raw_text"] is None and e["origin"]=="visual"
    assert (e["placement"]=="overlay")==overlay
    if overlay:
        assert d["review"]["notes"][0].startswith(f"time:{e['id']}:0-2000:")
    else:
        assert (e["start_ms"],e["end_ms"])==(frame["time_ms"],frame["time_ms"]+1)


def test_edit_keeps_stable_element_id(work):
    first=build(work)
    review=reviewed()
    review["elements"][0].update(translation="新译文",bbox=[1,2,3,4])
    assert build(work,review)["elements"][0]["id"]==first["elements"][0]["id"]


def test_scene_change_creates_new_display_id(work):
    f=read(work/"vision_candidates.json")["frames"][0]
    review=reviewed()
    review["titles"]["f2"]="第二幕"
    review["elements"].append(dict(review["elements"][0],frame_ids=["f2"]))
    scenes=[dict(id=f["scene_id"],frame_ids=[f["id"]],start_ms=0,end_ms=1000,boundary="start"),
            dict(id="two",frame_ids=["f2"],start_ms=1000,end_ms=2000,boundary="cut")]
    a,b=build(work,review,frames=[dict(f,time_ms=500),dict(f,id="f2",scene_id="two",time_ms=1500)],scenes=scenes)["elements"]
    assert a["id"]!=b["id"] and a["translation"]==b["translation"]


def test_speech_without_keyframe_is_retained(work):
    args=news(work)
    d=assembler.assemble(*args)
    a,b=d["elements"][-2:]
    assert a["frame_ids"]==[] and b["frame_ids"]==["f000001"]
    assert a["raw_text"]==b["raw_text"]=="Hello"
    assert d["frames"][0]["element_ids"]==[e["id"] for e in d["elements"] if e["frame_ids"]]
    assert len({e["type"] for e in d["elements"]})==7


@pytest.mark.parametrize("change",["omit_cue","duplicate_cue","omit_candidate","exclude_twice","raw","links","frame","ticker","time"])
def test_coverage_rejects_inconsistent_reviews(work,change):
    args=news(work)
    data=assembler.assemble(*args)
    elements=data["elements"]
    if change=="omit_cue": elements.pop(-2)
    if change=="duplicate_cue": elements.append(dict(elements[-2],id="more"))
    if change=="omit_candidate": elements[0]["candidate_ids"].pop()
    if change=="exclude_twice": data["review"]["notes"].append("excluded:c0:wrong")
    if change=="raw":elements[0]["raw_text"]="fake"
    if change=="links":data["frames"][0]["element_ids"].clear()
    if change=="frame":data["frames"].clear()
    if change=="ticker":elements[6].update(dynamic=False,dynamic_kind="none")
    if change=="time":elements[0].update(start_ms=0)
    with pytest.raises(MediaError):
        coverage.check_coverage(data,args[2],args[3],"zh-CN")


def test_excluded_candidates_require_reason(work):
    args=news(work)
    item=args[-1]["elements"].pop(0)
    excludes=args[-1]["excluded_candidates"]
    excludes.update(dict.fromkeys(item["candidate_ids"],"reflection"))
    data=assembler.assemble(*args)
    assert coverage.check_coverage(data,args[2],args[3],"zh-CN")["excluded"]==3
    excludes["c0"]=" "
    with pytest.raises(MediaError):assembler.assemble(*args)


@pytest.mark.parametrize("change",[dict(disposition="preserved",translation=None),dict(disposition="needs_review"),
    dict(translation=""),dict(bbox=[99,0,2,4]),dict(reason="/tmp/private"),dict(reason="Authorization: hidden"),
    dict(positions=[dict(frame_id="invalid",bbox=[1,2,3,4])]),dict(output="../x")])
def test_invalid_draft_never_replaces_bundle(work,change):
    prior=(work/"bundle.json").read_bytes()
    review=reviewed()
    review["elements"][0].update(change)
    with pytest.raises(MediaError): assembler.publish(work,begin_bundle(work),review)
    assert (work/"bundle.json").read_bytes()==prior


@pytest.mark.parametrize("filename",["bundle.json","vision_candidates.json","transcript.json","frames/f000001.jpg","media/source.mp4"])
def test_publish_rechecks_under_shared_lock(work,filename,monkeypatch):
    expected=begin_bundle(work)
    prior=(work/"bundle.json").read_bytes()
    original=assembler.publish_bundle
    def race(root,snapshot,data):
        assert snapshot is expected
        path=work/filename
        path.write_bytes(path.read_bytes()+b" ")
        original(root,snapshot,data)
    monkeypatch.setattr(assembler,"publish_bundle",race)
    with pytest.raises(MediaError) as exc:assembler.publish(work,expected,reviewed())
    assert exc.value.exit_code==(11 if filename=="bundle.json" else 3)
    assert (work/"bundle.json").read_bytes()==prior+(b" " if filename=="bundle.json" else b"")


def test_snapshot_cannot_be_refreshed_after_review(work):
    old=begin_bundle(work)
    assembler.publish(work,old,reviewed())
    with pytest.raises(MediaError):assembler.publish(work,old,reviewed())
    with locked(work),pytest.raises(MediaError) as err:assembler.publish(work,old,reviewed())
    assert err.value.exit_code==11
