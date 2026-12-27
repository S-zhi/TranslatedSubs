# 用 HTTP API 批量处理字幕

先用一条 12.5 秒的英文短片走完上传、查询和下载，再把同一套命令用到整个文件夹。目标是拿到一份中文字幕和一条可关闭字幕的 MP4。

## 备好短片与本地服务

下载[英文练习片](./media/learn/flower.mp4)，保留文件名 `flower.mp4`。按[模型设置](#wiki/models)准备 Tiny 和本地 CPU 英译中，打开终端，进入短片所在目录。以下命令在同一个 Bash 或 zsh 窗口内执行，需要 curl、Python 3 和 FFprobe。

```bash
api=http://127.0.0.1:8000/api
curl -fsS "$api/health"
ffprobe -v error -show_entries format=duration flower.mp4
```

服务应返回 JSON，原片时长约为 `12.5` 秒。示例使用未启用 API Token 的本机工作台。开启鉴权后，给每条工作台请求加上 `-H "Authorization: Bearer $API_TOKEN"`，令牌由运行环境提供。

## 上传一次，保存任务 ID

把下面的函数粘贴进终端。`mono` 只保留译文，`soft` 把它封装为可开关的字幕轨。工作台收到的是视频文件内容，路径只在本机 curl 读取文件时使用。

```bash
submit_video() {
  curl -fsS "$api/tasks/upload" \
    -F "file=@$1" -F sourceLang=en -F targetLang=zh-CN \
    -F model=local:tiny -F engine=local-opus-en-zh \
    -F mode=mono -F burn=soft |
    python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])'
}
id=$(submit_video flower.mp4)
echo "$id"
```

创建成功返回 HTTP 201，终端会显示以 `task_` 开头的 ID。此时任务可能还在排队。响应字段是 `id`，后面每一步都用它。如果没有取到 ID，先检查文件名与模型，再查工作台队列，避免重复提交。

## 等待完成并下载两份文件

下面的函数每 3 秒查询一次，最多查询 120 次。保存目录采用任务 ID，批量处理同名文件也能分开查看。

```bash
collect_video() {
  local task="$1" state count=0
  [ -n "$task" ] || return 1
  while [ "$count" -lt 120 ]; do
    state=$(curl -fsS "$api/tasks/$task" |
      python3 -c 'import json,sys; print(json.load(sys.stdin)["status"])') || return 1
    echo "$task $state"
    case "$state" in
      SUCCESS)
        mkdir -p "$task" || return 1
        curl -fsS "$api/tasks/$task/subtitle?locale=translated&format=srt" \
          -o "$task/zh.srt" || return 1
        curl -fsS "$api/tasks/$task/download" -o "$task/video.mp4" || return 1
        return 0 ;;
      FAILED|CANCELLED)
        curl -fsS "$api/tasks/$task"
        return 1 ;;
    esac
    count=$((count+1))
    sleep 3
  done
  echo "本次等待结束，可用原 ID 继续查询"
  return 1
}
collect_video "$id"
```

状态经过转写、翻译、封装等阶段，查询间隔较长时可能跳过中间状态。需要实时进度时可以另开终端，用 `curl -N` 请求 `GET /api/tasks/{id}/stream`。停止查询后，工作台仍会继续处理。

## 验收字幕，再扩成批量

```bash
head -n 12 "$id/zh.srt"
ffprobe -v error -select_streams s \
  -show_entries stream=codec_name "$id/video.mp4"
```

字幕中应出现时间码和中文，FFprobe 应显示 `codec_name=mov_text`。用能切换字幕轨的播放器打开 MP4，分别打开、关闭该轨，确认画面随之变化。可以下载[本次 API 生成的软字幕 MP4](./media/learn/flower-soft.mp4)对照。

对照[这次导出的中文初稿](./media/learn/flower-zh.srt)，文件中有三条字幕，第一句从 0.110 秒开始，4.110 秒结束。这里把花苞译成了「小红鸟」，可参照[校对示例](#wiki/edit)修正。不同模型的文字和断句可能略有差异。

确认首条合格后，把其他待处理文件放在 `incoming` 文件夹。下面的循环逐条提交，遇到失败立即停下。请提前确认目录里至少有一条 `.mp4` 文件。

```bash
for clip in incoming/*.mp4; do
  id=$(submit_video "$clip") || break
  printf '%s\t%s\n' "$id" "$clip" >> jobs.tsv
  collect_video "$id" || break
done
```

清单 `jobs.tsv` 保存了文件名和 ID。断线后先按清单查状态，再从尚未提交的文件继续。

## 取消、重试与故障判断

- **还在排队或运行**，要中止可执行 `curl -fsS -X POST "$api/tasks/$id/cancel"`，再查询状态确认 `CANCELLED`。
- **已失败或已取消**，查看详情中的 `error` 和 `errorCode`。排除故障后执行 `curl -fsS -X POST "$api/tasks/$id/retry"`，再运行 `collect_video "$id"`。重试沿用原任务 ID 和插件计划。
- **返回 409**，先查当前状态。已成功的任务不能直接重试，想换语言、模型或插件就重新创建。下载时遇到 409 还要查 `resourceStatus`，若为 `MISSING`，需恢复对应文件或重新处理。
- **返回 404**，核对任务 ID、服务地址，以及这条记录是否已被删除。

要让机器人自动接收处理结果，可继续[学习 Webhook](#wiki/webhook)。
