/* Browser UI localization. The bundled catalog contains interface copy only. */

import { LANG_LABEL } from "./constants.js";
import { LOCALIZED_TEXT, LOCALIZED_TEMPLATES } from "./locales.js";

export const UI_LOCALES = Object.freeze({
  "zh-CN": "简体中文",
  en: "English",
  hi: "हिन्दी",
  es: "Español",
  ar: "العربية",
  fr: "Français",
  pt: "Português",
  ru: "Русский",
});

const STORAGE_KEY = "subtrans_ui_locale";
const ATTRIBUTES = ["aria-label", "placeholder", "title", "alt", "content"];
const LANGUAGE_CODES = new Map(Object.entries(LANG_LABEL).map(([code, name]) => [name, code]));
const templatePatterns = new Map();
const sortedTemplates = Object.fromEntries(Object.entries(LOCALIZED_TEMPLATES).map(([code, messages]) => [
  code,
  Object.entries(messages).sort(([a], [b]) =>
    b.replace(/⟦\d+⟧/g, "").length - a.replace(/⟦\d+⟧/g, "").length),
]));
const originals = new WeakMap();
const lastRendered = new WeakMap();
const attributeOriginals = new WeakMap();
const attributeRendered = new WeakMap();
let locale = "zh-CN";
let observer;

export function normalizeLocale(value) {
  if (typeof value !== "string") return null;
  const match = value.trim().toLowerCase().replaceAll("_", "-");
  if (match === "zh" || match.startsWith("zh-")) return "zh-CN";
  return Object.keys(UI_LOCALES).find((code) => code.toLowerCase() === match)
    || Object.keys(UI_LOCALES).find((code) => code.toLowerCase().split("-")[0] === match.split("-")[0])
    || null;
}

function readPreference() {
  try { return localStorage.getItem(STORAGE_KEY); } catch (_) { return null; }
}

function savePreference(value) {
  try { localStorage.setItem(STORAGE_KEY, value); } catch (_) { /* private mode */ }
}

export function preferredLocale({ saved, configured, languages = [] } = {}) {
  return normalizeLocale(saved)
    || normalizeLocale(configured)
    || languages.map(normalizeLocale).find(Boolean)
    || "zh-CN";
}

export function getLocale() { return locale; }

const missingWhisperModel = {
  en: (model = "The current model") => `${model} is not ready or no longer exists. Fix it in model settings.`,
  hi: (model = "मौजूदा मॉडल") => `${model} तैयार नहीं है या अब मौजूद नहीं है। मॉडल की सेटिंग में जाकर इसे ठीक करें।`,
  es: (model = "El modelo actual") => `${model} no está listo o ya no existe. Corrige el problema en la configuración del modelo.`,
  ar: (model = "النموذج الحالي") => `${model} غير جاهز أو لم يعد موجودًا. أصلح المشكلة في إعدادات النموذج.`,
  fr: (model = "Le modèle actuel") => `${model} n’est pas prêt ou n’existe plus. Corrigez le problème dans les paramètres du modèle.`,
  pt: (model = "O modelo atual") => `${model} não está pronto ou não existe mais. Corrija o problema nas configurações do modelo.`,
  ru: (model = "Текущая модель") => `${model} не готова или больше не существует. Исправьте это в настройках модели.`,
};

const missingWhisperOption = {
  en: "(not ready or missing)", hi: "(तैयार नहीं है या मौजूद नहीं है)",
  es: "(no está listo o no existe)", ar: "(غير جاهز أو غير موجود)",
  fr: "(non prêt ou introuvable)", pt: "(não está pronto ou não existe)",
  ru: "(не готова или отсутствует)",
};

const MANUAL_TEXT = {
  "无法确认 Whisper 模型状态，请检查模型设置与服务连接。": {
    en: "Could not verify the Whisper model status. Check the model settings and the connection to the service.",
    hi: "Whisper मॉडल की स्थिति की पुष्टि नहीं हो सकी। मॉडल की सेटिंग और सेवा से कनेक्शन जाँचें।",
    es: "No se pudo verificar el estado del modelo Whisper. Comprueba la configuración del modelo y la conexión al servicio.",
    ar: "تعذّر التحقق من حالة نموذج Whisper. تحقق من إعدادات النموذج والاتصال بالخدمة.",
    fr: "Impossible de vérifier l’état du modèle Whisper. Vérifiez les paramètres du modèle et la connexion au service.",
    pt: "Não foi possível verificar o estado do modelo Whisper. Verifique as configurações do modelo e a conexão com o serviço.",
    ru: "Не удалось проверить состояние модели Whisper. Проверьте настройки модели и подключение к сервису.",
  },
  "由模型设置控制": {
    en: "Controlled by model settings", hi: "मॉडल की सेटिंग से नियंत्रित",
    es: "Se controla desde la configuración del modelo", ar: "يتم التحكم فيه من إعدادات النموذج",
    fr: "Géré dans les paramètres du modèle", pt: "Controlado pelas configurações do modelo",
    ru: "Управляется через настройки модели",
  },
  "没有已就绪的 Whisper 模型，请先从模型商店下载或导入。": {
    en: "No Whisper models are ready. Download or import one from the model store first.",
    hi: "कोई भी Whisper मॉडल तैयार नहीं है। पहले मॉडल स्टोर से कोई मॉडल डाउनलोड या इम्पोर्ट करें।",
    es: "No hay modelos Whisper listos. Primero descarga o importa uno desde la tienda de modelos.",
    ar: "لا توجد نماذج Whisper جاهزة. نزّل نموذجًا من متجر النماذج أو استورده أولًا.",
    fr: "Aucun modèle Whisper n’est prêt. Téléchargez ou importez d’abord un modèle depuis la boutique de modèles.",
    pt: "Nenhum modelo Whisper está pronto. Primeiro, baixe ou importe um modelo da loja de modelos.",
    ru: "Нет готовых моделей Whisper. Сначала скачайте или импортируйте модель из магазина моделей.",
  },
  "当前模型 未就绪或已不存在，请在模型设置中修复。": Object.fromEntries(
    Object.entries(missingWhisperModel).map(([code, format]) => [code, format()]),
  ),
  "所选 Whisper 模型已不可用，请在模型设置中修复。": {
    en: "The selected Whisper model is no longer available. Fix it in model settings.",
    hi: "चुना गया Whisper मॉडल अब उपलब्ध नहीं है। मॉडल की सेटिंग में जाकर इसे ठीक करें।",
    es: "El modelo Whisper seleccionado ya no está disponible. Corrige el problema en la configuración del modelo.",
    ar: "لم يعد نموذج Whisper المحدد متاحًا. أصلح المشكلة في إعدادات النموذج.",
    fr: "Le modèle Whisper sélectionné n’est plus disponible. Corrigez le problème dans les paramètres du modèle.",
    pt: "O modelo Whisper selecionado não está mais disponível. Corrija o problema nas configurações do modelo.",
    ru: "Выбранная модель Whisper больше недоступна. Исправьте это в настройках модели.",
  },
  "读取 Whisper 模型状态失败，请检查服务连接。": {
    en: "Could not read the Whisper model status. Check the connection to the service.",
    hi: "Whisper मॉडल की स्थिति पढ़ी नहीं जा सकी। सेवा से कनेक्शन जाँचें।",
    es: "No se pudo leer el estado del modelo Whisper. Comprueba la conexión al servicio.",
    ar: "تعذّرت قراءة حالة نموذج Whisper. تحقق من الاتصال بالخدمة.",
    fr: "Impossible de lire l’état du modèle Whisper. Vérifiez la connexion au service.",
    pt: "Não foi possível ler o estado do modelo Whisper. Verifique a conexão com o serviço.",
    ru: "Не удалось получить состояние модели Whisper. Проверьте подключение к сервису.",
  },
  "正在读取 Whisper 模型状态…": {
    en: "Reading Whisper model status…", hi: "Whisper मॉडल की स्थिति पढ़ी जा रही है…",
    es: "Leyendo el estado del modelo Whisper…", ar: "جارٍ قراءة حالة نموذج Whisper…",
    fr: "Lecture de l’état du modèle Whisper…", pt: "Lendo o estado do modelo Whisper…",
    ru: "Получение состояния модели Whisper…",
  },
  "无法确认 Whisper 模型状态，请稍后重试。": {
    en: "Could not verify the Whisper model status. Try again later.",
    hi: "Whisper मॉडल की स्थिति की पुष्टि नहीं हो सकी। थोड़ी देर बाद फिर कोशिश करें।",
    es: "No se pudo verificar el estado del modelo Whisper. Vuelve a intentarlo más tarde.",
    ar: "تعذّر التحقق من حالة نموذج Whisper. أعد المحاولة لاحقًا.",
    fr: "Impossible de vérifier l’état du modèle Whisper. Réessayez plus tard.",
    pt: "Não foi possível verificar o estado do modelo Whisper. Tente novamente mais tarde.",
    ru: "Не удалось проверить состояние модели Whisper. Повторите попытку позже.",
  },
  "界面语言": {
    en: "Interface language", hi: "इंटरफ़ेस भाषा", es: "Idioma de la interfaz",
    ar: "لغة الواجهة", fr: "Langue de l’interface",
    pt: "Idioma da interface", ru: "Язык интерфейса",
  },
  "硬烧录": {
    en: "Burned-in subtitles", hi: "वीडियो में स्थायी उपशीर्षक", es: "Subtítulos incrustados",
    ar: "ترجمة مدمجة", fr: "Sous-titres incrustés",
    pt: "Legendas embutidas", ru: "Вшитые субтитры",
  },
  "软字幕": {
    en: "Switchable subtitles", hi: "बदले जा सकने वाले उपशीर्षक", es: "Subtítulos opcionales",
    ar: "ترجمة قابلة للتبديل", fr: "Sous-titres activables",
    pt: "Legendas selecionáveis", ru: "Отключаемые субтитры",
  },
  "烧录方式": {
    en: "Subtitle output", hi: "उपशीर्षक आउटपुट", es: "Formato de subtítulos",
    ar: "نوع الترجمة", fr: "Type de sous-titres",
    pt: "Formato das legendas", ru: "Тип субтитров",
  },
  "确认后端已在运行：": {
    en: "Make sure the backend is running:", hi: "सुनिश्चित करें कि बैकएंड चल रहा है:",
    es: "Comprueba que el servidor esté en ejecución:", ar: "تأكد من تشغيل الخادم:",
    fr: "Vérifiez que le serveur fonctionne :",
    pt: "Verifique se o servidor está em execução:", ru: "Убедитесь, что сервер запущен:",
  },
};

const ENGLISH_OVERRIDES = {
  "快速开始": "Quick start", "MCP 调用": "MCP integration", "通知": "Notifications",
  "支持网站": "Supported sites", "源语言": "Source language", "目标语言": "Target language",
  "处理队列": "Processing queue", "翻译引擎": "Translation engine",
  "资源看板": "Storage dashboard", "字幕编辑": "Subtitle editor", "视频预览": "Video preview",
  "失败": "Failed", "软字幕（可开关）": "Switchable subtitles",
  "硬字幕": "Burned-in subtitles", "硬烧录": "Burned-in subtitles",
};

export function translate(source, selectedLocale = locale) {
  if (typeof source !== "string" || selectedLocale === "zh-CN") return source;
  const exact = MANUAL_TEXT[source]?.[selectedLocale]
    || (selectedLocale === "en" ? ENGLISH_OVERRIDES[source] : null)
    || LOCALIZED_TEXT[selectedLocale]?.[source];
  if (exact) return exact;
  if (source.endsWith(" · TranslatedSubs")) {
    return `${translate(source.slice(0, -" · TranslatedSubs".length), selectedLocale)} · TranslatedSubs`;
  }
  if (source.startsWith("• ")) {
    return `• ${translate(source.slice(2), selectedLocale)}`;
  }
  // Keep model names and option labels opaque, even when they resemble other templates.
  const modelSuffix = " 未就绪或已不存在，请在模型设置中修复。";
  const optionSuffix = "（未就绪或不存在）";
  if (source.length > modelSuffix.length && source.endsWith(modelSuffix) && Object.hasOwn(missingWhisperModel, selectedLocale)) {
    return missingWhisperModel[selectedLocale](source.slice(0, -modelSuffix.length));
  }
  if (source.length > optionSuffix.length && source.endsWith(optionSuffix) && Object.hasOwn(missingWhisperOption, selectedLocale)) {
    return `${source.slice(0, -optionSuffix.length)} ${missingWhisperOption[selectedLocale]}`;
  }
  const pair = source.split(" → ");
  if (pair.length === 2 && pair.every((name) => LANGUAGE_CODES.has(name))) {
    try {
      const names = new Intl.DisplayNames([selectedLocale], { type: "language" });
      return pair.map((name) => names.of(LANGUAGE_CODES.get(name))).join(" → ");
    } catch (_) { /* use template fallback */ }
  }
  for (const [pattern, translated] of sortedTemplates[selectedLocale] || []) {
    let regex = templatePatterns.get(pattern);
    if (!regex) {
      regex = new RegExp("^" + pattern.split(/⟦\d+⟧/).map((part) => part.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("(.+?)") + "$");
      templatePatterns.set(pattern, regex);
    }
    const match = source.match(regex);
    if (match) return translated.replace(/⟦(\d+)⟧/g, (_, index) => match[Number(index)] || "");
  }
  return source;
}

// Keep the original for subsequent locale changes even when rendering synchronously.
export function setTranslatedText(element, source) {
  element.textContent = translate(source);
  const node = element.firstChild;
  if (node?.nodeType === 3) {
    originals.set(node, source);
    lastRendered.set(node, node.nodeValue);
  }
}

function languageOption(option) {
  if (!option.parentElement?.matches("#sourceLang, #targetLang")) return null;
  if (option.value === "auto") return translate("自动检测");
  try {
    return new Intl.DisplayNames([locale], { type: "language" }).of(option.value) || option.value;
  } catch (_) {
    return option.value;
  }
}

function translateNode(node) {
  if (!node.parentElement || node.parentElement.closest("script, style, code, pre, textarea, [contenteditable], [data-i18n-ignore], #localePicker")) return;
  const current = node.nodeValue;
  if (!originals.has(node) || current !== lastRendered.get(node)) originals.set(node, current);
  const source = originals.get(node);
  const match = source.match(/^(\s*)([\s\S]*?)(\s*)$/);
  const translated = languageOption(node.parentElement)
    || translate(match[2]);
  const next = match[1] + translated + match[3];
  if (next !== current) node.nodeValue = next;
  lastRendered.set(node, next);
}

function translateAttributes(element) {
  if (element.closest("script, style, code, pre, [contenteditable], [data-i18n-ignore]")) return;
  let saved = attributeOriginals.get(element);
  let rendered = attributeRendered.get(element);
  if (!saved) {
    saved = new Map();
    rendered = new Map();
    attributeOriginals.set(element, saved);
    attributeRendered.set(element, rendered);
  }
  for (const name of ATTRIBUTES) {
    if (!element.hasAttribute(name)) continue;
    const current = element.getAttribute(name);
    if (!saved.has(name) || current !== rendered.get(name)) saved.set(name, current);
    const next = translate(saved.get(name));
    if (next !== current) element.setAttribute(name, next);
    rendered.set(name, next);
  }
}

function translateTree(root) {
  if (!root) return;
  if (root.nodeType === 3) {
    translateNode(root);
    return;
  }
  if (root.nodeType !== 1) return;
  translateAttributes(root);
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    if (walker.currentNode.nodeType === 3) translateNode(walker.currentNode);
    else translateAttributes(walker.currentNode);
  }
}

export function setLocale(nextLocale, { persist = true } = {}) {
  const normalized = normalizeLocale(nextLocale);
  if (!normalized) return false;
  locale = normalized;
  if (persist) savePreference(locale);
  document.documentElement.lang = locale;
  document.documentElement.dir = locale === "ar" ? "rtl" : "ltr";
  const picker = document.getElementById("localePicker");
  if (picker) picker.value = locale;
  translateTree(document.documentElement);
  document.dispatchEvent(new CustomEvent("localechange", { detail: { locale } }));
  return true;
}

export function initI18n() {
  const picker = document.getElementById("localePicker");
  if (picker) {
    picker.replaceChildren(...Object.entries(UI_LOCALES).map(([code, name]) => {
      const option = document.createElement("option");
      option.value = code;
      option.textContent = name;
      return option;
    }));
    picker.addEventListener("change", () => setLocale(picker.value));
  }
  setLocale(preferredLocale({
    saved: readPreference(),
    configured: window.APP_CONFIG?.UI_LOCALE,
    languages: navigator.languages || [navigator.language],
  }), { persist: false });
  observer = new MutationObserver((mutations) => {
    for (const mutation of mutations) {
      if (mutation.type === "characterData") translateTree(mutation.target);
      else if (mutation.type === "attributes") translateAttributes(mutation.target);
      else for (const node of mutation.addedNodes) translateTree(node);
    }
  });
  observer.observe(document.documentElement, {
    subtree: true, childList: true, characterData: true,
    attributes: true, attributeFilter: ATTRIBUTES,
  });
  const nativeConfirm = window.confirm.bind(window);
  window.confirm = (message) => nativeConfirm(translate(String(message)));
}
