from ..vision.layout import iou

PRIORITY = [
    "banner",
    "data_box",
    "subheadline",
    "badge",
    "in_frame_text",
    "speech",
    "ticker",
]


def expanded(box, dx, dy):
    x, y, w, h = box
    left, top = max(0, x - dx), max(0, y - dy)
    return [left, top, min(100, x + w + dx) - left, min(100, y + h + dy) - top]


def intersects(a, b):
    return a["start_ms"] < b["end_ms"] and b["start_ms"] < a["end_ms"]


def plan(a, frame=None):
    d = a.data
    video = d["video"]
    width, height = video["width"], video["height"]
    protected = d["protected_regions"] + a.visual.get("protected_regions", [])
    candidates = {c["id"]: c for c in a.visual.get("candidates", [])}
    frames = {f["id"]: f for f in a.visual.get("frames", [])}
    results = []
    for e in sorted(d["elements"], key=lambda e: PRIORITY.index(e["type"])):
        speech = e["type"] == "speech"
        if frame and e["id"] not in frame["element_ids"]:
            continue
        if not frame and a.layers not in ("both", "speech" if speech else "visual"):
            continue
        box = e["bbox"]
        if frame:
            box = next(
                (p["bbox"] for p in e["positions"] if p["frame_id"] == frame["id"]), box
            )
        pad = max(2, 0.06 * box[3] * height / 100)
        area = expanded(box, pad * 100 / width, pad * 100 / height)
        color = e["background_color"] or ("#141922" if speech else None)
        reason = None
        evidence = [candidates[k] for k in e["candidate_ids"]]
        if not color and evidence:
            color = evidence[0]["background_color"]
        if e["placement"] == "panel_only" or e["disposition"] != "translated":
            reason = e["reason"] or "仅面板"
        elif not frame and (e["dynamic"] or any(c["dynamic"] for c in evidence)):
            reason = "动态区域"
        elif (
            not frame
            and not speech
            and any(p["bbox"] != e["bbox"] for p in e["positions"])
        ):
            reason = "位置变化"
        elif (
            not frame
            and not speech
            and any(
                intersects(e, r) and iou(area, r["bbox"])
                for r in a.visual.get("dynamic_regions", [])
            )
        ):
            reason = "动态区域"
        elif (
            not frame
            and e["origin"] == "ocr"
            and (
                all(frames[k]["selection"] == "review" for k in e["frame_ids"])
                or any("motion_uncertain" in c["review_flags"] for c in evidence)
                or any(
                    e["start_ms"] < c["start_ms"] or e["end_ms"] > c["end_ms"]
                    for c in evidence
                )
            )
        ):
            reason = "时间待核对"
        elif any(
            intersects(e, r)
            and iou(area, expanded(r["bbox"], r["bbox"][2] * 0.1, r["bbox"][3] * 0.1))
            for r in protected
        ):
            reason = "避免遮挡人脸"
        elif not color:
            reason = "背景待核对"
        elif any(
            not p["reason"] and intersects(e, p["element"]) and iou(area, p["area"])
            for p in results
        ):
            reason = "画面空间不足"
        flags = sorted(set(flag for c in evidence for flag in c["review_flags"]))
        results.append(
            dict(element=e, area=area, color=color, reason=reason, flags=flags)
        )
    return results
