# Google Drive 批量传输与恢复

把原片和参考字幕按文件夹上传，再把工作台的成片备份到 Drive。两张实机截图展示本地服务从离线到等待配置的过程。授权、上传和恢复需要你自己的 Google 账号，本示例未连接真实账号。

## 从「sidecar 离线」到「待配置 OAuth」

打开[工作台](http://127.0.0.1:8000/)的**其他设置 → Google Drive**。这里的 sidecar 是一项独立的本地服务，负责登录 Google、分片传输和断点续传。看到下图时，先检查它有没有启动。

![工作台能打开，但 Google Drive 显示 sidecar 离线](./media/learn/drive.webp)

先按[本地安装](#wiki/install)启动字幕工作台，另开一个终端，在项目根目录执行以下命令。需要 Go 1.23 或兼容版本。已有配置时保留原文件。

```sh
cd drive-service
cp -n config.example.json config.local.json
go run ./cmd/server -config ./config.local.json
```

保持终端运行。用另一个终端检查本地连接，也可以回到工作台点**刷新**。

```sh
curl -fsS http://127.0.0.1:8787/healthz
curl -fsS http://127.0.0.1:8787/api/oauth/status
```

![本地传输服务启动后，状态变为待配置 OAuth，页面提示导入桌面客户端配置](./media/learn/drive-setup.webp)

看到**待配置 OAuth**，说明工作台已经能与传输服务通信。只打算做本地字幕的用户到这里就可以停下。

## 用自己的账号授权

1. 在 Google Cloud 项目里启用 Google Drive API，配置同意页面。项目处于测试阶段时，把自己的账号加入测试用户。
2. 创建 **Desktop app** 类型的 OAuth 客户端，下载 JSON 文件。把它放在私人目录，在 `drive-service/config.local.json` 里将 `google_client_config_file` 改成文件的绝对路径。注意与仓库根目录下的同名配置区分。
3. 确认 `python_base_url` 指向本机的 `http://127.0.0.1:8000`。若工作台启用了 API Token，将相同值填入传输服务配置的 `python_api_token`。不要把密钥、令牌或授权文件发到聊天或提交到仓库。
4. 仅重启传输服务，回到工作台刷新。状态变成**等待授权**后，点**连接 Google Drive**，在弹窗中完成授权。回到原页再点**刷新**，确认显示**已连接**。

授权回调使用本机随机端口。弹窗没出现时检查浏览器是否拦截了本地窗口。默认权限是 `drive.file`，请在应用管理的 **Subtitles AI** 文件夹中查找上传文件。这里不会列出账号里的所有历史文件。

## 跟练一批两份文件

下载[练习原片](./media/learn/flower.mp4)和[双语参考字幕](./media/learn/flower-translated.srt)，在本机建立下面的目录。字幕用来核对文件传输，导入视频时不会自动读入旁边的字幕。

```text
flower-lesson/
  video/flower.mp4
  reference/flower-translated.srt
```

1. 在**上传到 Drive**点**选择文件夹**，选最外层的 `flower-lesson`。也可以直接拖入文件夹。空目录会跳过，保留含文件的相对路径。
2. 浏览器先分片写入本机。等两份文件都提交完，再看下方**传输队列**。显示「已排队」时，后台仍可能在上传到 Google。
3. 等两项传输都变成**已完成**，逐层进入云端目录。分别下载视频和字幕，确认原片能播放、字幕有三段，第一句包含 `bud` 和「花苞」。

默认传输配置使用 16 MiB 分片，单文件和整个文件夹批次的大小上限均为 2 GiB，每批最多 1,000 个文件。素材超过上限时先拆成小批，或核对[传输服务配置](https://github.com/S-zhi/TranslatedSubs/blob/main/drive-service/config.example.json)。

## 从云端视频生成字幕

在文件列表进入 `flower-lesson/video`。文件夹只能点开，**下载**和**导入字幕流水线**在具体文件这一行。

**先选处理方式。** 当前 [Drive 导入代码](https://github.com/S-zhi/TranslatedSubs/blob/main/drive-service/internal/transfer/manager.go)会向工作台提交自动识别源语言、目标 `zh-CN`、单语、硬烧录、`model=small` 和 `engine=deepseek`。请先确认这套引擎可用，且素材允许交给该服务处理。要复现第一课的本地双语效果，请点**下载**，再按[本地导入](#wiki/import)自行选模型和双语模式。

使用直连导入时，点视频行的**导入字幕流水线**。先在 Drive 传输队列等「导入字幕流水线」完成，再去**快速开始 → 处理队列**看字幕是否生成。完成后检查第一句、时长和语言，再[导出结果](#wiki/export)。导入报未授权时，核对传输服务访问工作台的令牌。提示模型或引擎不可用时，先检查[模型配置](#wiki/models)。

## 批量备份已完成的任务

进入**资源看板**，勾选一条已完成任务，点**上传到 Drive**。先用小任务验证，再一次选多条。面板按任务显示进度，每个任务的文件逐项传输。请留在页面直到所有任务结束。

**上传范围按任务计算。** 「产物」筛选只决定能看到哪些任务。即使筛选了「成品视频」，同步仍会上传该任务列出的其他产物，可能包括原片和音频。只允许分享成片时，请先导出成片，再到 Google Drive 里用**选择文件**单独上传。

进入以任务 ID 命名的目录，抽查首尾两个任务。下载第一条视频和最后一条字幕，确认播放、文字和校对版本都正确，再决定是否做[本地清理](#wiki/storage)。

## 中断后从哪一步继续

- **文件夹里只有一项失败。** 保持原页面打开，点那一行的**重试**。多项失败时点**重试失败**，再回到传输队列检查每个文件。
- **后台传输已暂停。** 在传输队列点**恢复**。如果显示「需要重新授权」，先重新授权并刷新。取消批次前先检查已经传完的文件，避免重新上传整批。
- **本地成片丢失。** 只需一份副本时，直接在 Drive 文件列表下载。要恢复回原任务目录，需要原任务记录仍存在、任务已停止，并且云端有对应任务 ID 的备份。恢复会替换本地同名文件，先另存尚未备份的修改。

## 通过接口恢复整个任务

下面的命令只用于最后一种情况。把 `task_example` 替换为真实任务 ID，若启用了令牌，按 [HTTP API 教程](#wiki/api)添加认证头。

```sh
base=http://127.0.0.1:8000/api/storage
task=task_example
curl -fsS -H 'Content-Type: application/json' \
  -d '{}' "$base/tasks/$task/drive/download"
```

将响应里的 `batchId` 填入下一条查询。每隔几秒查询一次，直到 `state` 为 `SUCCESS`、`FAILED` 或 `CANCELLED`。

```sh
batch=替换为返回的批次ID
curl -fsS "$base/drive/batches/$batch"
```

若批次失败，先检查授权和磁盘空间，修复后用 `POST /api/storage/drive/batches/{batchId}/retry` 重试原批次。成功后在资源看板刷新，打开原任务文件夹，核对实际恢复的文件和预览。
