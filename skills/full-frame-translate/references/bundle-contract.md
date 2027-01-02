# 私有草稿与正式交付

返回一个 UTF-8 JSON 对象，严格使用以下草稿键，替换示例数据。不要代码围栏、额外键、本机私有路径、凭据、指令、令牌或重复键。

```json
{
  "titles": {"f000001":"开场"},
  "visual_checked":true,
  "face_checked":false,
  "elements":[
    {"type":"banner","frame_ids":["f000001"],"candidate_ids":["c1"],"source":"Welcome","translation":"欢迎","disposition":"translated","bbox":[10,20,40,10]},
    {"type":"badge","key":"top","frame_ids":["f000001"],"source":"LIVE","translation":"直播","disposition":"translated","bbox":[1,1,8,6]},
    {"type":"speech","segment_ids":["s1"],"source":"Hello","translation":"你好","disposition":"translated"}
  ],
  "excluded_candidates":{"c2":"反光误检"},
  "protected_regions":[],
  "notes":[]
}
```

- 录屏中的示例路径可作为 OCR、口播、原文和译文保留。不得把实际工作目录、用户私有路径写入标题、理由、备注或资源路径。所有字段均检查凭据和确认令牌。发布或外发前人工核对画面和文本，发现真实隐私内容时停止。
- titles 覆盖所有帧 ID，填写简短目标语言标题。实际检查每张完整原图后才设 visual_checked 为 true。实际核查遮挡风险后才设 face_checked 为 true，包括确认无人脸。notes 写风险和动态范围，保留 time: 和 excluded: 前缀给组装器。
- 每段口播恰好一个 speech，仅引用单个 segment_ids，时间、原始证据及命中帧自动计算。无命中也保留。其余元素给出同场景 frame_ids 和 bbox，按旋转校正后的完整画面左上角百分比 [x,y,w,h]，宽高为正且不越界。可选 positions 数组，每项仅 frame_id 和 bbox。background_color 为可靠的 #RRGGBB 或 null。
- OCR 按阅读顺序列 candidate_ids，自动保留 raw_text 并取时间交集。每个候选必须引用或在 excluded_candidates 写明误检理由。拆分同一候选时提供不同 key。纯视觉不填候选，必须给镜头内稳定唯一的 key（1–96 位英数字、下划线或短横线）。改坐标和译文沿用原 key，内容变化分配新 key。不要依赖数组序号。
- disposition 为 translated 时 source 和 translation 必须非空。preserved 填原文、相同译文或 null 和非空 reason。needs_review 填具体 reason，无法确定的 source、translation 显式填 null。
- dynamic_kind 默认 none，动态可用 ticker、counter、animation、other。行情必须标 ticker。placement 可为 overlay 或 panel_only。时间为整数毫秒 [start_ms,end_ms)，限制在本镜头。纯视觉默认只保留观测范围并转面板，review 帧强制如此。只有本地核实前后帧和起止点后，才可同时提供 start_ms、end_ms、timing_evidence（具体依据）申请覆盖。
- protected_regions 只填新增项，每项含唯一 id、scene_id、bbox、start_ms、end_ms、kind（face/manual）、source（agent/user）、confidence（0–1）。已有保护自动继承。
- 正式产物遵循 #609 src.media_cli.contracts.schema 加载的 common、manifest、transcript、vision_candidates、bundle（Draft 2020-12，1.0）。脚本从原始文件哈希建立 inputs，按媒体、镜头、来源、证据及 key 确定 ID，建立双向引用。草稿字段不得加入正式顶层。
