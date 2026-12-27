# 本地安装与启动

这节课从一台空白电脑开始，启动可上传文件、制作双语字幕的本地工作台。已有工作台地址的读者可以直接去[配置模型](#wiki/models)。文中的 `127.0.0.1` 只指运行服务的电脑。

## 准备运行环境

首次安装需联网。准备 Git、Python 3.10–3.12、uv、Redis、FFmpeg 和 FFprobe。要把字幕压进画面，FFmpeg 还需要带 libass 的 `subtitles` 滤镜。

以下以安装了 Homebrew 的 macOS 为例，已有工具可跳过。Ubuntu 和 Debian 用户可先按 [Linux 部署指南](https://github.com/S-zhi/TranslatedSubs/blob/main/docs/quick-start-linux.md)准备系统依赖。

```bash
brew install git uv redis ffmpeg-full
brew services start redis
export PATH="$(brew --prefix ffmpeg-full)/bin:$PATH"
```

在**同一个终端**做三项检查，再继续安装。Redis 应回复 `PONG`，第二条应显示 FFprobe 版本，最后一条应列出 `subtitles`。

```bash
redis-cli ping
ffprobe -version
ffmpeg -hide_banner -filters | grep " subtitles "
```

若最后一条没有输出，运行 `which ffmpeg` 确认用到的是刚安装的版本。上面的 `export` 只在当前终端生效，换窗口后可能需要重设。

## 获取代码并安装依赖

新安装时，在准备存放项目的目录运行下面两条命令。已有源码的用户可以直接进入项目根目录，确认能看到 `pyproject.toml`。

```bash
git clone https://github.com/S-zhi/TranslatedSubs.git
cd TranslatedSubs
```

安装本课需要的本地翻译依赖，复制一份本机配置。`cp -n` 会保留已有配置。这个步骤准备运行环境，转写与翻译的模型文件稍后在工作台下载。

```bash
uv sync --python 3.12 --extra local-translation
cp -n config.example.json config.local.json
```

新配置默认连接本机 6379 端口的 Redis。使用其他 Redis 时，修改 `config.local.json` 中的 `redis.url`，并为这套工作台单独设置 `redis.namespace`。业务设置保存在 Redis，视频和字幕默认保存在项目的 `data` 目录。

> 从旧版迁移时，先备份 Redis 和 SQLite，按[旧配置迁移说明](https://github.com/S-zhi/TranslatedSubs/blob/main/docs/local-quick-start.md)操作。服务启动时不会自动导入旧版 `.env`。

## 启动工作台

在项目根目录运行下面的命令。保持终端开启，等服务开始监听后，在同一台电脑打开[本机工作台](http://127.0.0.1:8000/)。看到 **快速开始** 和 **处理队列**，就进入了实际处理视频的页面。

```bash
uv run --extra local-translation python -m src.cli --host 127.0.0.1 --port 8000
```

- 打不开页面时，先看启动终端。若 Redis 连接失败，核对配置里的地址和端口。若提示端口已占用，先检查该地址是否已运行工作台。
- 收到 `401` 时，在 **其他设置 → 后端连接 · API Token** 填写部署方提供的令牌，点 **保存并刷新**。凭据保存在当前标签页的会话中。
- 下次使用时，确认 Redis 正在运行，再进入项目目录执行同一条启动命令。任务结束后，在服务终端按 `Ctrl+C` 即可停止。

## 验证能做哪些任务

打开[服务检查](http://127.0.0.1:8000/api/health)，看到 `"ok": true` 说明接口可以响应。接着打开[环境检查](http://127.0.0.1:8000/api/health/ready)，即使网页正常返回，也要看正文里的 `ok` 和 `missing`。

- **完整流程**。`ok` 为 `true` 时默认处理流程的基础环境就绪。接着[配置转写和翻译模型](#wiki/models)。
- **只有软字幕可用**。若只缺 `subtitles` 滤镜，且 `capabilities.soft_burn` 与 `initialized` 都是 `true`，可以先选[软字幕](#wiki/style)。要做硬字幕，修正 FFmpeg 路径后重启服务。
- **只下载链接**。先看 `capabilities.download`。YouTube 还需要在服务端[检查 JavaScript 运行环境](#wiki/import/5)。

## 完成第一次验收

模型准备好后，[下载英文练习片](./media/learn/flower.mp4)，在 **快速开始** 上传，选择英语到中文、双语字幕和已支持的烧录方式。点 **开始处理**，等队列完成。

在 **预览** 里听开头英文、看中文字幕，再打开 **字幕编辑** 检查原文和译文。能下载并打开成片，才算跑完第一次任务。需要逐步对照时，可以回看[完整练习](#wiki)。
