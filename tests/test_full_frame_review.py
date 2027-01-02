import pytest
from full_frame_support import FIX,add_ocr,assembler,build,coverage,news,reviewed
from src.media_cli.contracts import read,validate

pytest_plugins=["media_fixtures"]


def test_raw_ocr_is_preserved_after_correction(work):
    items=assembler.assemble(*news(work))["elements"]
    assert [(e["raw_text"],e["source"],e["translation"]) for e in items[4:6]]==[
        ("$38.000","$58,000","58,000 美元"),("$37.000","$57,000","57,000 美元")]
    assert items[1]["source"]=="CUBA" and items[3]["translation"]=="Claude 概率 60%"


def test_opening_title_is_one_element(work):
    item,=[e for e in assembler.assemble(*news(work))["elements"] if e["type"]=="banner"]
    assert len(item["candidate_ids"])==3
    assert item["source"]=="1,000,000 SIMULATIONS OF NEXT YEAR"


def test_protest_signs_do_not_merge(work):
    signs=[e for e in assembler.assemble(*news(work))["elements"] if e["type"]=="in_frame_text"]
    assert [e["source"] for e in signs]==["NOT HERE","TOO LOUD","TURN IT OFF","ENOUGH","OUR WATER"]
    assert signs[1]["raw_text"]=="LOUD"


def test_ticker_keeps_visible_fragment(work):
    ticker=assembler.assemble(*news(work))["elements"][6]
    assert ticker["dynamic"] and ticker["translation"]=="行情 GOOGL +5"


def test_numeric_conflict_requires_review(work):
    args=news(work)
    item=args[-1]["elements"][4]
    item.update(translation="99 美元")
    data=assembler.assemble(*args)
    assert "numeric_check:"+data["elements"][4]["id"] in coverage.check_coverage(data,*args[2:4],"zh-CN")["warnings"]
    item.update(source=None,translation=None,disposition="needs_review",reason="首位数字模糊")
    e=assembler.assemble(*args)["elements"][4]
    assert e["translation"] is None and e["placement"]=="panel_only"


def test_recap_18_rows_keep_correct_probabilities(work):
    expected,video,vision,speech,review=news(work)
    for column,rows in enumerate(read(FIX/"missing_probability.json")):
        for row,(date,value) in enumerate(rows):
            rid="r"+str(len(vision["raw_boxes"]))
            box=[column*50,row*10,48,9]
            percent=f"{value}%"
            table=dict(table_id="t",column_index=column,row_index=row,label_box_ids=[],text_box_ids=[],
                       value_box_ids=[] if value==1 else [rid],value_text=None if value==1 else percent,
                       value_bbox=None if value==1 else box)
            source=f"{date} Event {row} {percent}"
            add_ocr(vision,review,"in_frame_text",[source if value!=1 else "OCT 28 Event 5"],source,
                    f"{date} 事件 {row} {percent}",box,table)
    validate("vision_candidates",vision)
    data=assembler.assemble(expected,video,vision,speech,review)
    rows=data["elements"][-18:]
    assert [int(e["translation"].split()[-1][:-1]) for e in rows]==[60,15,85,55,30,51,43,60,45,30,54,55,60,44,1,8,83,13]
    assert "%" not in rows[-4]["raw_text"]
    assert len({e["id"] for e in rows if e["source"].startswith("NOV 16")})==2


def test_code_can_be_preserved_with_reason(work):
    review=reviewed()
    review["elements"]=[dict(item,type="in_frame_text",frame_ids=["f000001"]) for item in read(FIX/"synthetic_screencast.json")]
    items=build(work,review)["elements"]
    assert items[2]["source"]=="git status" and items[2]["reason"]
    assert items[3]["source"].startswith("    ")
