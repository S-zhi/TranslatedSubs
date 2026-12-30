# 硬字幕样式与预览 API

在 Web 编辑器中打开样式面板会切换到源视频。预览取当前译文草稿，在双语模式下把两行字幕的首行视为原文、次行视为译文。换序只改变位置。无法拆分时保留原顺序。浏览器在视频实际画面内叠加文字，字形、换行、描边和透明度可能与 libass 略有差异。缺少源视频时请先恢复资源。

保存任务样式不改 SRT 和成片。选择重烧时依次保存字幕、保存样式、提交重烧。失败后仍可下载原成片，已保存的调整可用于下次重烧。设置默认值仅影响同一业务配置实例之后创建的任务。软字幕使用播放器外观，切换到软字幕保留任务的硬字幕设置。

## 安装与验证

运行 `uv sync --locked`，用 `uv run python -c 'import fontTools, regex'` 验证字面解析和字素处理依赖。无需新增常驻服务。硬字幕需要 FFmpeg 的 subtitles 滤镜、FFprobe 和可用的授权字体。Linux 可安装 `fontconfig fonts-noto-cjk`，Docker 已包含二者。桌面版使用打包字体和 Fontconfig 配置。自行部署可安装 OFL 的 Noto Sans CJK SC 常规和粗体。也支持通过同样验证的 Noto Serif CJK SC 和 Noto Sans SC。

```sh
ffmpeg -hide_banner -filters | grep subtitles
fc-list | grep Noto
curl -fsS http://127.0.0.1:8000/api/settings/subtitle-styles
```

按部署要求附带 API Token 或使用桌面会话。fc-list 只供诊断，最终以接口的 fonts 为准。服务端用 FFmpeg/libass 检查实际选中的常规和粗体字面、许可、字形与渲染结果。安装字体后可重启服务或等待探测缓存过期（最长 60 秒）。字体缺失时查看 warnings、fallbackFontId 和 resolvedFontId。无法找到可用字体或所需字形时，硬烧录会报错，可改用软字幕。

## 接口

- `GET /api/settings/subtitle-styles` 返回 templates、limits、fonts、defaultSelection 和业务配置 revision。每个模板含完整的 v1 style 和原始布局参数 metrics。浏览器通过 `GET /api/settings/subtitle-styles/fonts/{font_id}/{weight}` 获取经验证的预览字面，weight 为 400 或 700。
- `PATCH /api/settings/runtime` 使用 `If-Match` 传当前配置版本，正文示例为 `{"default_subtitle_style":{"kind":"preset","preset":"dark_box"}}`。传 `{"default_subtitle_style":null}` 恢复系统默认。该键保存在 Redis 业务配置中。
- `POST /api/tasks` 和 `POST /api/tasks/upload` 省略 subtitleStyle 表示“我的默认样式”。显式传 classic_bilingual、dark_box、mobile_large 之一可覆盖默认。任务创建时冻结选择和模板，重试沿用任务设置。SQLite 自动从 v3 升到 v4，旧任务沿用原预设或系统默认。
- `GET /api/tasks/{id}/subtitle-style` 返回 selection、任务样式 revision、成片 renderedStyleRevision 和字体状态。任务版本与配置版本独立。
- `PUT /api/tasks/{id}/subtitle-style` 正文示例为 `{"expectedRevision":1,"selection":{"kind":"preset","preset":"mobile_large"}}`。任务忙或版本冲突返回 409，请重新读取。重复保存相同选择不增加版本。
- `POST /api/tasks/{id}/subtitles/burn` 可传 `{"mode":"hard","background":true,"expectedStyleRevision":2}`，使用已保存的任务样式。旧客户端显式传入的预设在硬烧成功后才写回。
- `GET /api/tasks/{id}/subtitle?format=ass&locale=translated` 按当前保存的字幕和样式动态生成。优先探测源视频，再探测成片，均不可用时采用 1280×720，响应头 X-Subtitle-Resolution 为 estimated。

任务和全局默认均接受 `{"kind":"custom","style":...}`。复制模板完整 style 后修改，不接受任意字体名、ASS 或滤镜参数。参见[跨端样例](../tests/fixtures/subtitle-styles-v1.json)。primary 为译文，secondary 为原文。字号 16–96、描边 0–12 按视频短边相对 720 缩放，底部边距为画面高度的 0–30%。颜色采用 #RRGGBB，opacity 为 0–100 的整数，100 表示不透明。order 可选 translation_top 或 original_top。
