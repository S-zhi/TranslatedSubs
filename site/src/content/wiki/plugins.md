# 插件管理与二次开发

先让一条任务单独使用新的转写参数，再写一个只翻译花朵短片的插件。两次练习都不需要改变其他任务的默认设置。

## 创建独立的转写实例

打开工作台的[插件管理](http://127.0.0.1:8000/settings?tab=plugins)，点击**新增实例**。同一份转写代码可以保存多组参数，每组都有自己的实例 ID。

![新增插件实例时，给转写阶段的 Whisper 实现填写 ID 和显示名称。图中为保存前的草稿。](./media/learn/plugins.webp)

1. 实例 ID 填 `lesson-whisper`，显示名称填「微课转写」，处理阶段选「转写」，插件实现选「Whisper 转写」。
2. 勾选**启用此实例**。将 **Beam size** 设为 `3`，其余参数沿用原值。这个数控制解码时保留的候选数量，可以在同一段人声上比较速度与识别结果。
3. 模型 / 引擎来源选择**沿用任务 / 当前模型（不绑定）**，再点**保存实例**。在列表里确认新实例已启用，暂时保留原来的默认实例。

如果团队希望所有任务都使用同一个模型，可改为绑定指定模型卡。任务页会提示参数来源，并锁定受绑定控制的选择。

## 把实例用到一条任务

下载[英文练习片](./media/learn/flower.mp4)。先按[首条字幕教程](#wiki)用原设置提交一次。再用同一个文件打开**高级插件选择**，点**刷新插件**，只在转写阶段选择「微课转写」，其余选项保持一致，提交第二次。

分别下载两份原文字幕，比对第一句是 `bird` 还是 `bud`，再检查第三句的断句。模型、输入或候选数不同都可能影响转写，两次结果也可能相同。

在 [API 上传示例](#wiki/api)里，可以给 curl 加上下面的表单字段。链接任务使用 JSON 请求体时，`pluginInstances` 直接传对象。

```bash
-F 'pluginInstances={"transcribe":"lesson-whisper"}'
```

上传任务会跳过链接下载阶段。排查下载插件时，请换成[视频链接](#wiki/import)创建任务。

## 换用 Cobalt 下载链接

已有自托管或获授权的 Cobalt 服务时，可以只给一条链接任务换下载器。工作台不提供公共实例。以下用同机部署的 `http://127.0.0.1:9000/` 举例。

1. 在工作台后端所在环境执行 `curl -fsS http://127.0.0.1:9000/`，检查返回的 `cobalt.version` 和 `cobalt.services`。容器部署时请换成后端可达的地址。
2. 在**插件管理**新增实例，ID 填 `cobalt-local`，名称填「本地下载」，阶段选「下载」，实现选「Cobalt 下载」。填入服务根地址，匿名实例选 `anonymous`，**失败后切换**先选 `none`，保存。
3. 在链接任务的**高级插件选择**中将下载阶段设为「本地下载」。先用一条有权处理的短片做仅下载测试，取回文件确认能完整播放，再启用字幕提交新任务。Cobalt 的探测结果可能没有格式列表。
4. 要在连接超时或上游服务临时故障时改用 yt-dlp，可以将**失败后切换**改为 `ytdlp`。缺少密钥或鉴权失败仍需修正配置。需要密钥时选 `api_key`，通过[运行时设置](https://github.com/S-zhi/TranslatedSubs/blob/main/docs/cobalt-download.md)保存共享密钥，勿放进服务地址。

## 处理版本冲突与旧任务

- **已有任务**保存创建时的插件实现、版本和配置。之后把 Beam size 从 3 改为 5，重试旧任务仍沿用 3。要测试新参数，请新建任务。
- **保存返回 409**，若提示版本变化，点击**刷新版本并保留输入**，核对其他人的修改再保存。通过接口写入时，先读 `GET /api/settings/plugins/instances`，把返回的全局 `revision` 作为数字发送，例如 `If-Match: 12`。这里的 12 是示例值，和插件实现版本 1 含义不同。
- **无法停用或删除**，检查该实例是否为阶段默认值，或仍由运行、排队中的任务引用。先切换默认值，等相关任务结束，再处理实例。

## 写一个能跑的翻译插件

下面用固定词表将第一句英文翻成中文，保留原时间码。它只处理这一条示例，方便先验证注册、读写、取消检查和结果校验。直接在仓库根目录运行，临时目录会在退出时清理。

```bash
uv run python - <<'PY'
from pathlib import Path
from tempfile import TemporaryDirectory
from src.plugin_system.context import FakeContext
from src.plugin_system.contracts import TranslateRequest, TranslateResult
from src.plugin_system.errors import PluginError
from src.plugin_system.manager import PluginManager
from src.plugin_system.manifest import PluginManifest
from src.plugin_system.registry import PluginRegistry

class LessonSession:
    def __init__(self, context):
        self.context = context

    def validate(self, request):
        if request.mode != "mono" or request.target_lang != "zh-CN":
            raise PluginError("invalid_input", "translate", "lesson.words",
                              "仅支持单语中文")

    def run(self, request):
        self.context.check_cancelled()
        text = request.original_srt.read_text(encoding="utf-8")
        table = {"Look closely at the little red bud.": "仔细看看这朵红色的小花苞。"}
        number, timing, line = text.strip().splitlines()
        output = "\n".join([number, timing, table[line]]) + "\n"
        request.output_srt.write_text(output, encoding="utf-8")
        return TranslateResult(request.output_srt, 1, False)

    def close(self):
        pass

class LessonFactory:
    stage = "translate"
    manifest = PluginManifest("lesson.words", stage,
                              operations=frozenset({stage}))

    def create_session(self, config, context):
        return LessonSession(context)

registry = PluginRegistry()
registry.register(LessonFactory.manifest, LessonFactory())
with TemporaryDirectory() as folder:
    root = Path(folder)
    source = root / "original.srt"
    source.write_text("1\n00:00:00,110 --> 00:00:04,110\n"
                      "Look closely at the little red bud.\n", encoding="utf-8")
    request = TranslateRequest("translate", "translate", "translate", source,
                               root / "translated.srt", "en", "zh-CN", "mono")
    result = PluginManager(registry).run(
        "lesson.words", "1", request, {}, FakeContext(task_dir=root)
    )
    text = result.translated_srt.read_text(encoding="utf-8")
    assert result.segments == 1 and "小花苞" in text
    print(text)
PY
```

终端应显示编号 1、`00:00:00,110 --> 00:00:04,110` 和「仔细看看这朵红色的小花苞。」把请求最后的 `"mono"` 改成 `"bilingual"` 再执行，应该在校验阶段看到「仅支持单语中文」。

## 接到工作台并做回归

上面的注册表随脚本退出而释放。要让完整插件出现在工作台，还需要完成以下接线。

1. 参考[内置翻译实现](https://github.com/S-zhi/TranslatedSubs/blob/main/src/plugins/builtin/translator_engine.py)支持多条字幕、双语模式及异常处理。读写宿主传入的文件路径，循环处理时检查取消状态，释放模型和网络连接。
2. 给工厂补上 `describe`、`validate_config`、`preflight`，分别说明表单字段、校验配置和检查运行依赖。可参考[独立工厂示例](https://github.com/S-zhi/TranslatedSubs/blob/main/src/plugins/builtin/downloader_cobalt.py)。配置只保存凭据引用。
3. 在 [factories()](https://github.com/S-zhi/TranslatedSubs/blob/main/src/plugins/builtin/__init__.py) 返回值中加入工厂。重启工作台，查询 [catalog](http://127.0.0.1:8000/api/settings/plugins/catalog)，检查新增 ID 和实现版本，再给它创建实例。
4. 参照[插件集成测试](https://github.com/S-zhi/TranslatedSubs/blob/main/tests/test_plugin_vertical_slice.py)增加自己插件的成功、错误和取消用例。运行相关测试，再用同一练习片走一次完整任务，检查时间轴和译文。

```bash
uv run pytest -q tests/test_plugin_vertical_slice.py tests/test_plugin_selection.py
```

若新增了内置实现，也要同步检查目录测试里对插件数量和列表的断言。接入约定见[插件接口文档](https://github.com/S-zhi/TranslatedSubs/blob/main/docs/pipeline-plugin-v1/contracts-v1.md)。
