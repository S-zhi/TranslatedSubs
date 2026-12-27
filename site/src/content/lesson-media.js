// Compare the same frame at 2.1s in the source, draft and three rendered styles.
export const mediaRoot = './media/learn/';
export const lessonClips = {
  start: [
    { file: 'guide', label: '完整演示', poster: 'final', chapters: [[4, '模型'], [14, '导入'], [24, '校对'], [38, '重烧'], [44, '导出'], [49, '成片']] },
    { file: 'source', label: '英文原片', note: '听三句英文旁白。下载这段无烧录字幕的原片，跟着下方步骤做一遍。' },
    { file: 'draft', label: '机器初稿', note: '第一句被识别成了 “bird”，中文也跟着变成了“小红鸟”。' },
    { file: 'final', label: '校对成片', note: '“bud” 指画面里的花苞。对照机器初稿，检查第一句的中英文是否都已改好。' },
  ],
  style: [
    { file: 'final', label: '经典影院双语', note: '中文在上，英文在下。看第一句，比较两行的字号和描边。' },
    { file: 'dark', label: '黑底沉浸框', note: '注意花朵变亮时的字幕底色，再对照经典样式看画面被遮住的范围。' },
    { file: 'large', label: '移动端大字', note: '在手机上比较第一句的占宽和下边距，检查长句是否挡住主体。' },
  ],
};

export const clipSource = file => mediaRoot + (file === 'source' ? 'flower.mp4' : 'flower-' + file + '.mp4');

// Intrinsic sizes prevent lazy loading from shifting deep links to later steps.
export const screenshotSizes = {
  audio: [964, 551], 'drive-setup': [968, 354], drive: [974, 359], editor: [880, 535],
  engine: [591, 442], export: [656, 573], input: [936, 367], mcp: [972, 365],
  plugins: [931, 325], probe: [962, 545], 'proof-final': [881, 605], queue: [970, 211],
  storage: [973, 287], tiny: [936, 278], version: [686, 158], voice: [927, 109],
};

export const lessonSteps = [
  ['tiny', '准备转写模型', '在模型设置中找到 Whisper Tiny，下载并设为当前。卡片应显示「已就绪」。'],
  ['engine', '确认翻译引擎', '在其他设置中下载并转换本地 CPU 英译中，启用、保存，再做一次离线检测。'],
  ['input', '提交英文原片', '导入 flower.mp4，选英语、中文（中国）、硬烧录和双语。确认经典影院双语后点「开始处理」。'],
  ['queue', '找到已完成的任务', '在处理队列切到「已完成」，核对 flower、双语对照和硬烧录。点 CC 进入字幕编辑。'],
  ['version', '留一份机器初稿', '在版本框输入 auto 并保存。再切回当前主字幕，把版本框留空。'],
  ['editor', '找出误听的词', '搜索 bird，听第一句并看画面。把两栏英文改为 bud，再把译文中的「小红鸟」改成「小花苞」。'],
  ['proof-final', '保存并重新烧录', '核对三句，保存当前主字幕。选硬字幕和经典影院双语，重新烧录，切到带字幕视频复查。'],
  ['export', '导出视频和字幕', '在队列下载视频。到视频预览下载译文字幕（SRT），打开文件核对三段中英双语。'],
];
