"""Build #609 evidence from small offline model responses."""

import sys
from pathlib import Path

from src.media_cli.contracts import read,validate
from src.media_cli.workspace import begin_bundle

TESTS = Path(__file__).parent
SKILL = TESTS.parent/"skills/full-frame-translate"
FIX = TESTS/"fixtures/full_frame_translate"
sys.path.insert(0,str(SKILL/"scripts"))
import assemble_bundle as assembler  # noqa: E402
import check_coverage as coverage  # noqa: E402


def reviewed():
    return read(FIX/"frames_only.json")


def build(work, review=None, **changes):
    expected = begin_bundle(work)
    video,vision,speech = assembler.inputs(work,expected)
    vision.update(changes)
    validate("vision_candidates",vision)
    return assembler.assemble(expected,video,vision,speech,review or reviewed())


def add_ocr(vision,review,kind,parts,source,translation,box,table=None):
    ids=[]
    for text in parts:
        key = str(len(vision["raw_boxes"]))
        raw, candidate = "r"+key, "c"+key
        ids.append(candidate)
        vision["raw_boxes"].append(dict(id=raw,frame_id="f000001",raw_text=text,confidence=.91,bbox=box,
            quad=[[0,0],[1,0],[1,1],[0,1]],low_confidence=False,**{"pass":"primary"}))
        obs=dict(frame_id="f000001",bbox=box,raw_box_ids=[raw],raw_text=text,confidence=.91)
        dynamic = kind=="ticker"
        vision["candidates"].append(dict(id=candidate,scene_id="scene_000001",bbox=box,start_ms=100,end_ms=1900,
            dynamic=dynamic,dynamic_kind="ticker" if dynamic else "none",background_color=None,frame_ids=["f000001"],
            raw_box_ids=[raw],raw_text=text,confidence=.91,min_confidence=.91,layout="table_row" if table else "single",
            background_confidence=.8,observations=[obs],table=table,review_flags=["missing_value"] if table and not table["value_text"] else []))
    review["elements"].append(dict(type=kind,candidate_ids=ids,source=source,translation=translation,frame_ids=["f000001"],
                                  disposition="translated",bbox=box,dynamic_kind="ticker" if kind=="ticker" else "none"))


def news(work):
    expected=begin_bundle(work)
    video,vision,speech=assembler.inputs(work,expected)
    vision.update(status="ok",reason=None,ocr_backend="rapidocr",warnings=[])
    review=reviewed()
    review["elements"].clear()
    for i,row in enumerate(read(FIX/"synthetic_news.json")):
        add_ocr(vision,review,*row,[1,1+i*8,45,6])
    speech.update(status="ok",language="en",reason=None)
    for i,(start,end) in enumerate([(0,10),(10,1999)]):
        word=dict(id=f"w{i}",source_segment=i+1,text="Hello",start_ms=start,end_ms=end)
        speech["words"].append(word)
        speech["segments"].append(dict(word,id=f"s{i}",word_ids=[word["id"]],fallback_reason=None))
        review["elements"].append(dict(type="speech",segment_ids=[f"s{i}"],source="Hello",translation="你好",disposition="translated"))
    validate("transcript",speech)
    validate("vision_candidates",vision)
    return expected,video,vision,speech,review
