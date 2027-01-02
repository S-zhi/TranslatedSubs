import json
import httpx
import pytest
from full_frame_support import assembler,reviewed
import multimodal_adapter as adapter
from src.media_cli.errors import MediaError
from src.media_cli.workspace import begin_bundle

pytest_plugins = ["media_fixtures", "full_frame_offline"]


def invoke(work,monkeypatch,replies,calls,protocol="openai"):
    for name,value in dict(PROTOCOL=protocol,ENDPOINT="https://example.invalid/messages",MODEL="vision",API_KEY="runtime-only").items():
        monkeypatch.setenv("FFT_"+name,value)
    monkeypatch.setattr(adapter.time,"sleep",lambda _:None)
    def respond(request):
        calls.append(request)
        value=replies.pop(0)
        if isinstance(value,int):return httpx.Response(value)
        if value is None:raise httpx.ReadTimeout("timeout")
        text=value if isinstance(value,str) else json.dumps(value)
        return httpx.Response(200,json=dict(choices=[dict(message=dict(content=text))]) if protocol=="openai" else dict(content=[dict(text=text)]))
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        return adapter.draft(work,begin_bundle(work),"zh-CN",client)


@pytest.mark.parametrize("protocol",["openai","anthropic"])
def test_compatible_response_and_scope(work,monkeypatch,protocol):
    calls=[]
    result=invoke(work,monkeypatch,[reviewed()],calls,protocol)
    assembler.publish(work,begin_bundle(work),result)
    request,=calls
    body=request.content.decode()
    for text in ("runtime-only",str(work),"manifest.json","review-v1-","source.mp4","frames/","Cookie"):
        assert text not in body
    assert "/9j/" in body
    if protocol=="openai":
        assert request.headers["Authorization"]=="Bearer runtime-only" and "image_url" in body
    else:
        assert request.headers["x-api-key"]=="runtime-only" and "media_type" in body


@pytest.mark.parametrize("invalid",["{",{},dict(confirm=True),dict(output="../unsafe"),dict(visual_checked=False),
                                    dict(elements=[dict(reviewed()["elements"][0],type="menu")]),
                                    dict(elements=[dict(reviewed()["elements"][0],timing_evidence="trust")])])
def test_malformed_model_output_is_rejected(work,monkeypatch,invalid):
    if invalid: invalid=dict(reviewed(),**invalid) if isinstance(invalid,dict) else invalid
    calls=[]
    old=(work/"bundle.json").read_bytes()
    with pytest.raises(MediaError,match="invalid provider review"):
        invoke(work,monkeypatch,[invalid,invalid],calls)
    assert len(calls)==2 and (work/"bundle.json").read_bytes()==old


@pytest.mark.parametrize("responses",[[401],[400],[429,503,None]])
def test_provider_retries_are_bounded(work,monkeypatch,responses):
    calls=[]
    with pytest.raises(MediaError):invoke(work,monkeypatch,responses,calls)
    assert not responses


def test_provider_repair(work,monkeypatch):
    assert invoke(work,monkeypatch,[429,None,"{",reviewed()],[])==reviewed()


def test_unsorted_segments_assigned_once_across_scenes(pipeline, monkeypatch):
    work = pipeline(audio=True, cuts=[1000], speech=[(0, 0.9, "One"), (1, 2, "Two")])
    inputs = adapter.inputs

    def reversed_inputs(*args):
        # The on-disk contract enforces order. Exercise the adapter independently.
        video, vision, speech = inputs(*args)
        speech["segments"].reverse()
        return video, vision, speech

    monkeypatch.setattr(adapter, "inputs", reversed_inputs)
    replies = []
    for i, text in enumerate(["One", "Two"], 1):
        reply = reviewed()
        reply["titles"] = {f"f{i:06}": text}
        reply["elements"] = [
            dict(
                type="speech",
                segment_ids=[f"s{i:06}"],
                source=text,
                translation=str(i),
                disposition="translated",
            )
        ]
        replies.append(reply)

    calls = []
    result = invoke(work, monkeypatch, replies, calls)
    batches = []
    for request in calls:
        prompt = json.loads(request.content)["messages"][0]["content"][0]["text"]
        evidence = json.loads(prompt.splitlines()[-1])
        batches.append([cue["id"] for cue in evidence["segments"]])
    assert batches == [["s000001"], ["s000002"]]
    assert [item["segment_ids"] for item in result["elements"]] == batches
    assembler.publish(work, begin_bundle(work), result)
