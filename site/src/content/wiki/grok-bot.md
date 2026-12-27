# Grok Bot 快速接入

让 Grok Bot 装好字幕工作台并保存用法。试跑通过后，在同一对话里只发英文视频链接，就能拿到带中英字幕的 MP4 和可编辑的 SRT 字幕。

## 首次发给 Grok Bot

点 **复制整段**，直接粘贴发送。项目地址已经写好。[Grok Bot 的云电脑](https://docs.grok.com/grok-bot/computer-and-apps)会下载模型和视频，请只发送你有权在云端处理的素材。

```prompt
请在你的云电脑上部署这个项目，帮我自动制作双语字幕。
https://github.com/S-zhi/TranslatedSubs

1. 按 docs/local-quick-start.md 和 docs/GROK_BOT.md 安装依赖、启动工作台，保留已有配置。只监听本机，不开通付费服务。用带 libass 的 FFmpeg，下载并启用 Whisper Tiny 和 local-opus-en-zh，检查 /api/health/ready。

2. 给仓库里的 site/public/media/learn/flower.mp4 建一个仅本机可用的临时链接，用它试跑，画质选 best。保留原声，把英文和简体中文字幕烧进画面，另存双语 SRT。检查视频和字幕，把两个文件发回本对话，关闭临时文件服务。

3. 试跑成功后，把流程保存为“视频双语字幕”技能并启用。以后我在这里单独发一条英文视频链接，就按上述设置直接处理，无需再问参数。服务停了就先恢复。每个任务只提交一次，用 POST /api/tasks 返回的 id 主动查进度，不等 Webhook。完成后发回 MP4 和 SRT 附件。遇到权限不足、无法保存技能或处理失败，告诉我卡在哪一步、需要我做什么。
```

## 检查样片和字幕

打开 Grok Bot 发回的 **MP4**，应该能看到 [12.5 秒的花朵短片](./media/learn/flower.mp4)，听到英文旁白。关掉播放器的字幕开关，画面上的中英文仍然可见。再打开 **SRT**，检查时间码和中英文两行文字。

在本机工作台试跑时，Whisper Tiny 把第一句的 `bud`（花苞）听成了 `bird`（鸟）。如果你也看到「小红鸟」，只需[校对字幕](#wiki/edit)，不用重装工作台。

如果只收到任务编号或 `127.0.0.1` 地址，让它用原任务取回文件，别重复提交。试跑通过后，确认它已[保存技能](https://docs.grok.com/grok-bot/skills-routines-and-automations)，再发下一条链接。

## 以后只发视频链接

在同一对话里单独发送一条公开视频链接，例如[导入课的英文短片](#wiki/import/2)。确认 Grok Bot 直接发回新视频的 MP4 和 SRT。需要单独下载原片时，把「仅下载」和链接一起发。默认模型只支持英译中，其他语种需要[配置支持该语种的引擎](#wiki/models/5)。

如果它只总结了视频，先确认当前 Bot 启用了「视频双语字幕」技能。如果样片成功，换成平台链接后却[下载失败](#wiki/faq/2)，让 Bot 检查云电脑能否访问对应视频。

此流程通过[任务 API](#wiki/api)查询结果。已有工作台的用户也可以[通过 MCP 接入](#wiki/mcp)。只有想让服务主动通知机器人时，才需要另配 [Webhook](#wiki/webhook)。
