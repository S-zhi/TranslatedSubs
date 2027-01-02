import { test } from "node:test";
import assert from "node:assert/strict";
import { normalizeLocale, translate } from "../js/i18n.js";
import { resolveTaskWhisperState } from "../js/task-whisper.js";

const ready = [{ name: "tiny", status: "READY" }];
function state(model, runtimeManaged = true, items = ready) {
  return resolveTaskWhisperState({ items, settings: { whisper: { model, runtimeManaged } } });
}

const messages = {
  unknown: resolveTaskWhisperState({}).message,
  locked: state("tiny").message,
  empty: state("", false, []).message,
  current: state("").message,
  unavailable: "所选 Whisper 模型已不可用，请在模型设置中修复。",
  failed: "读取 Whisper 模型状态失败，请检查服务连接。",
  loading: "正在读取 Whisper 模型状态…",
  retry: "无法确认 Whisper 模型状态，请稍后重试。",
};

const expected = {
  en: {
    alias: "en-US", unknown: "Check the model settings", locked: "Controlled by model settings",
    empty: "Download or import", current: "The current model", unavailable: "no longer available",
    failed: "Could not read", loading: "Reading Whisper", retry: "Try again later",
    missing: "is not ready or no longer exists", option: "(not ready or missing)",
  },
  hi: {
    alias: "hi_IN", unknown: "मॉडल की सेटिंग और", locked: "से नियंत्रित",
    empty: "डाउनलोड या इम्पोर्ट", current: "मौजूदा मॉडल", unavailable: "अब उपलब्ध नहीं है",
    failed: "पढ़ी नहीं जा सकी", loading: "पढ़ी जा रही है", retry: "फिर कोशिश करें",
    missing: "तैयार नहीं है या अब मौजूद नहीं है", option: "(तैयार नहीं है या मौजूद नहीं है)",
  },
  es: {
    alias: "es-MX", unknown: "Comprueba la configuración", locked: "Se controla",
    empty: "descarga o importa", current: "El modelo actual", unavailable: "ya no está disponible",
    failed: "No se pudo leer", loading: "Leyendo", retry: "Vuelve a intentarlo",
    missing: "no está listo o ya no existe", option: "(no está listo o no existe)",
  },
  ar: {
    alias: "ar-EG", unknown: "تحقق من إعدادات", locked: "يتم التحكم",
    empty: "متجر النماذج", current: "النموذج الحالي", unavailable: "لم يعد نموذج",
    failed: "تعذّرت قراءة", loading: "جارٍ قراءة", retry: "أعد المحاولة",
    missing: "غير جاهز أو لم يعد موجودًا", option: "(غير جاهز أو غير موجود)",
  },
  fr: {
    alias: "FR_fr", unknown: "Vérifiez les paramètres", locked: "Géré dans",
    empty: "Téléchargez ou importez", current: "Le modèle actuel", unavailable: "n’est plus disponible",
    failed: "Impossible de lire", loading: "Lecture de", retry: "Réessayez plus tard",
    missing: "n’est pas prêt ou n’existe plus", option: "(non prêt ou introuvable)",
  },
  pt: {
    alias: " pt_BR ", unknown: "Verifique as configurações", locked: "Controlado pelas",
    empty: "baixe ou importe", current: "O modelo atual", unavailable: "não está mais disponível",
    failed: "Não foi possível ler", loading: "Lendo", retry: "Tente novamente",
    missing: "não está pronto ou não existe mais", option: "(não está pronto ou não existe)",
  },
  ru: {
    alias: "ru-RU", unknown: "Проверьте настройки", locked: "Управляется через",
    empty: "скачайте или импортируйте", current: "Текущая модель", unavailable: "больше недоступна",
    failed: "Не удалось получить", loading: "Получение состояния", retry: "Повторите попытку",
    missing: "не готова или больше не существует", option: "(не готова или отсутствует)",
  },
};

const names = ["large-v3", "medium", "small", "base", "tiny", "remote:org/Écho  β 🎙",
  "custom:模型/$& $$ $1 $` $' \"A&B\" ⟦1⟧", "下载测试"];
const suffix = " 未就绪或已不存在，请在模型设置中修复。";
const option = (label) => label + "（未就绪或不存在）";

for (const [locale, words] of Object.entries(expected)) {
  test(`Whisper task and console messages in ${locale}`, () => {
    assert.equal(normalizeLocale(words.alias), locale);
    for (const [key, source] of Object.entries(messages)) {
      const result = translate(source, locale);
      assert.ok(result.includes(words[key]), `${key}: ${result}`);
      assert.doesNotMatch(result, /\p{Script=Han}/u);
      assert.equal(translate(`• ${source} · TranslatedSubs`, locale), `• ${result} · TranslatedSubs`);
    }
  });

  test(`Whisper names and labels stay literal in ${locale}`, () => {
    const current = translate(messages.current, locale);
    assert.ok(current.startsWith(words.current + " " + words.missing));
    const translatedSuffix = current.slice(words.current.length);
    for (const name of names) {
      const normalized = name.includes(":") ? name : "local:" + name;
      const missing = state(name, true, []);
      assert.equal(missing.message, normalized + suffix);
      for (const model of [normalized, name]) {
        const result = translate(model + suffix, locale);
        assert.equal(result, model + translatedSuffix);
        assert.doesNotMatch(result.slice(model.length), /\p{Script=Han}/u);
        assert.equal(translate(option(model), locale), model + " " + words.option);
        assert.equal(translate(`• ${model + suffix} · TranslatedSubs`, locale), `• ${result} · TranslatedSubs`);
      }
    }
    const label = "本地 · large-v3 · 高精度";
    assert.equal(translate(option(label), locale), label + " " + words.option);
  });
}

test("Chinese and unsupported locales preserve all Whisper copy", () => {
  for (const locale of ["zh-CN", normalizeLocale("zh-Hans-CN"), "xx"]) {
    for (const source of [...Object.values(messages), state("base").message, option("local:base")]) {
      assert.equal(translate(source, locale), source);
    }
  }
});

test("unlocked ready models have no hint and unrelated text is untouched", () => {
  const items = [...ready, { name: "base", status: "READY" }];
  for (const result of [state("base", false, items), state("", false), state("", false, items.slice(1))]) {
    assert.equal(result.message, "");
    assert.equal(result.ok, true);
  }
  for (const locale of Object.keys(expected)) {
    for (const source of ["", "Whisper local:tiny", "local:base 未就绪", option("tiny") + "?", "test" + suffix + "!"]) {
      assert.equal(translate(source, locale), source);
    }
  }
});
