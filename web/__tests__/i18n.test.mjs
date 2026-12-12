import { test } from "node:test";
import assert from "node:assert/strict";
import { normalizeLocale, preferredLocale, translate, UI_LOCALES } from "../js/i18n.js";
import { LOCALIZED_TEXT, LOCALIZED_TEMPLATES } from "../js/locales.js";

test("the requested interface locales have bundled translations", () => {
  assert.deepEqual(Object.keys(UI_LOCALES), ["zh-CN", "en", "hi", "es", "ar", "fr", "pt", "ru"]);
  assert.deepEqual(Object.keys(LOCALIZED_TEXT), ["en", "hi", "es", "ar", "fr", "pt", "ru"]);
  assert.deepEqual(Object.keys(LOCALIZED_TEMPLATES), ["en", "hi", "es", "ar", "fr", "pt", "ru"]);
  for (const locale of Object.keys(UI_LOCALES).filter((item) => item !== "zh-CN")) {
    assert.deepEqual(Object.keys(LOCALIZED_TEXT[locale]).sort(), Object.keys(LOCALIZED_TEXT.en).sort(), locale);
    assert.notEqual(translate("开始处理", locale), "开始处理", locale);
    assert.notEqual(translate("目标语言", locale), "目标语言", locale);
    for (const [source, target] of Object.entries(LOCALIZED_TEMPLATES[locale])) {
      assert.deepEqual(source.match(/⟦\d+⟧/g)?.sort(), target.match(/⟦\d+⟧/g)?.sort(), locale);
    }
  }
});

test("model guidance has complete translations in every supported locale", () => {
  const modelGuidance = [
    "本地模型优先使用 CPU；通过下方模型库管理本机模型；仅已就绪的模型可以设为当前模型。",
    "由模型设置统一管理 Whisper",
    "启用后新任务使用当前模型；关闭后可在任务页选择已就绪模型",
    "当前模型缺失或未就绪，请选择一个已就绪模型",
  ];
  for (const locale of Object.keys(UI_LOCALES).filter((item) => item !== "zh-CN")) {
    for (const source of modelGuidance) {
      const target = LOCALIZED_TEXT[locale][source];
      assert.ok(target?.trim(), `${locale}: ${source}`);
      assert.notEqual(target, source, `${locale}: ${source}`);
      assert.equal(translate(source, locale), target, `${locale}: ${source}`);
    }
  }
});

test("a saved locale takes precedence over deployment and browser defaults", () => {
  assert.equal(preferredLocale({ saved: "ur", configured: "es", languages: ["fr-FR"] }), "es");
  assert.equal(preferredLocale({ saved: "bn", configured: "auto", languages: ["fr-FR"] }), "fr");
  assert.equal(preferredLocale({ saved: "invalid", configured: "pt", languages: ["en-US"] }), "pt");
  assert.equal(preferredLocale({ configured: "auto", languages: ["ar-EG"] }), "ar");
  assert.equal(normalizeLocale("zh-Hans-CN"), "zh-CN");
});

test("dynamic task labels localize without changing task values", () => {
  assert.equal(translate("英语 → 简体中文", "en"), "English → Chinese (China)");
  assert.equal(translate("已选 3 项", "en"), "3 items selected");
  assert.equal(translate("任务 · TranslatedSubs", "en"), "Task · TranslatedSubs");
  assert.equal(translate("• 字幕编辑 · TranslatedSubs", "en"), "• Subtitle editing · TranslatedSubs");
  assert.equal(translate("• 任务 · TranslatedSubs", "en"), "• Task · TranslatedSubs");
  assert.equal(translate("开始处理", "zh-CN"), "开始处理");
});

test("localized guidance keeps subtitle filenames exact", () => {
  const guidance = "先在「任务」里跑一次完整流水线，生成 original.srt / translated.srt 后再回来。";
  for (const locale of Object.keys(UI_LOCALES).filter((item) => item !== "zh-CN")) {
    assert.ok(translate(guidance, locale).includes("original.srt"), locale);
    assert.ok(translate(guidance, locale).includes("translated.srt"), locale);
  }
});

test("queue and storage status, diagnostic hints, and templates localize in every supported locale", () => {
  const sources = [
    "生成配音",
    "封装配音",
    "生成配音中",
    "封装配音中",
    "配音已生成",
    "配音已清理",
    "配音失败",
    "配音中",
    "下载配音视频",
    "请在本地模型设置中下载并检查 Whisper 模型",
    "检查设置页中的模型密钥或已保存的翻译引擎配置",
    "需要 API Token",
    "当前筛选条件下无匹配任务产物",
    "确定要清理所选任务吗？\n\n运行中任务会被自动跳过。\n该操作不可撤销。",
  ];
  const templates = [
    "资源缺失原因：磁盘故障或读写错误 (errno: 5)",
    "检查 ffmpeg 是否安装且带 <code>libass</code>",
    "共 4 个已完成任务",
    "源视频 1.2 GB · 共 4 个已完成任务",
    "1/2 个任务 · 3/4 个产物已完成 · TRANSFERRING",
    "确定要清理所选任务的「成品视频」类产物吗？\n\n当前仅清理该类别产物，运行中任务会被自动跳过。\n该操作不可撤销。",
  ];
  for (const locale of Object.keys(UI_LOCALES).filter((item) => item !== "zh-CN")) {
    assert.deepEqual(
      Object.keys(LOCALIZED_TEMPLATES[locale]).sort(),
      Object.keys(LOCALIZED_TEMPLATES.en).sort(),
      locale,
    );
    for (const source of sources) {
      const translated = translate(source, locale);
      assert.ok(translated.trim(), `${locale}: ${source}`);
      assert.notEqual(translated, source, `${locale}: ${source}`);
    }
    for (const sample of templates) {
      const translated = translate(sample, locale);
      assert.notEqual(translated, sample, `${locale}: ${sample}`);
      assert.ok(!translated.includes("⟦"), `${locale}: unresolved placeholder in ${translated}`);
    }
    assert.ok(translate("检查 ffmpeg 是否安装且带 <code>libass</code>", locale).includes("<code>libass</code>"), locale);
  }
});
