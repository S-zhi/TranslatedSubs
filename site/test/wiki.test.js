import assert from 'node:assert/strict';
import { existsSync, readdirSync, readFileSync } from 'node:fs';
import test from 'node:test';
import { clipSource, lessonClips, lessonSteps, mediaRoot, screenshotSizes } from '../src/content/lesson-media.js';
import { buildWiki, resolveWikiHash, searchArticles, wikiHref } from '../src/lib/wiki.js';

const dir = new URL('../src/content/wiki/', import.meta.url);
const sources = Object.fromEntries(readdirSync(dir).filter(file => file.endsWith('.md')).map(file =>
  [`./${file}`, readFileSync(new URL(file, dir), 'utf8')],
));
const articles = buildWiki(sources);

test('every Markdown file has one entry, a title, an introduction and addressable sections', () => {
  assert.deepEqual(articles.map(item => `./${item.slug}.md`).sort(), Object.keys(sources).sort());
  assert.equal(articles[0].href, wikiHref());
  for (const article of articles) {
    const { title, slug, intro, sections } = article;
    assert.match(sources[`./${slug}.md`], /^# .+/);
    assert.ok(title && intro && sections.length, slug);
    assert.equal(resolveWikiHash(articles, article.href).article, article);
    for (const section of sections) {
      assert.ok(section.heading && section.body, section.href);
      assert.deepEqual(resolveWikiHash(articles, section.href), { article, section });
    }
  }
});

test('all internal article links, local screenshots and repository references exist', () => {
  const routes = new Set(articles.flatMap(item => [item.href, ...item.sections.map(section => section.href)]));
  for (const source of Object.values(sources)) {
    for (const [, url] of source.matchAll(/\]\(([^)]+)\)/g)) {
      if (url.startsWith('#')) assert.ok(routes.has(url), url);
      else if (url.startsWith('./')) assert.ok(existsSync(new URL('../public/' + url, import.meta.url)), url);
      else if (url.includes('/blob/main/')) assert.ok(existsSync(new URL('../../' + url.split('/blob/main/')[1], import.meta.url)), url);
      else assert.ok(url.startsWith('http://127.0.0.1:8000/') || new URL(url).protocol === 'https:', url);
    }
  }
});

test('unknown articles and out-of-range section links can be recovered', () => {
  assert.equal(resolveWikiHash(articles, '#wiki/unknown').article, undefined);
  const { article, section } = resolveWikiHash(articles, '#wiki/models/404');
  assert.equal(article.href, '#wiki/models');
  assert.equal(section, undefined);
});

test('search prefers titles, links to answers and handles mixed Chinese and English', () => {
  for (const [term, target] of [
    ['   YouTube ', '#wiki/import'], ['403', '#wiki/faq/2'], ['Whisper', '#wiki/models/1'],
    ['原文 vTt', '#wiki/export/2'], ['SRT', '#wiki/export/2'], ['重新烧录', '#wiki/edit'],
    ['下载并转换', '#wiki/models/2'], ['单句循环', '#wiki/edit/2'],
  ]) {
    assert.equal(searchArticles(articles, term)[0]?.href, target, term);
  }
  assert.deepEqual(searchArticles(articles, '没有这条教程'), []);
  assert.deepEqual(searchArticles(articles, '   '), []);
});

test('the installation and task walkthroughs match the workbench controls', () => {
  assert.match(sources['./install.md'], /uv run --extra local-translation python -m src\.cli --host 127\.0\.0\.1 --port 8000/);
  const workbench = readFileSync(new URL('../../web/index.html', import.meta.url), 'utf8');
  for (const label of ['开始处理', '经典影院双语', '处理队列', '字幕编辑', '重新烧录']) {
    assert.ok(workbench.includes(label) && sources['./start.md'].includes(label), label);
  }
  const preview = readFileSync(new URL('../../web/js/ui-preview.js', import.meta.url), 'utf8');
  for (const label of ['译文字幕（SRT）', '译文字幕（VTT）', '原文字幕（SRT）', '原文字幕（VTT）']) {
    assert.ok(preview.includes(label) && sources['./export.md'].includes(label), label);
  }
});

test('the walkthrough uses local clips, posters, timed chapters and real workbench screenshots', () => {
  const resource = name => new URL('../public/' + name, import.meta.url);
  for (const [slug, clips] of Object.entries(lessonClips)) {
    assert.ok(articles.some(article => article.slug === slug), slug);
    const captions = readFileSync(resource(mediaRoot + 'flower-guide.vtt'), 'utf8');
    for (const { file, poster, chapters } of clips) {
      assert.ok(existsSync(resource(clipSource(file))), file);
      assert.ok(existsSync(resource(mediaRoot + 'poster-' + (poster || file) + '.webp')), file);
      for (const [time, step] of chapters ?? []) {
        assert.ok(captions.includes('00:00:' + String(time).padStart(2, '0') + '.000 -->'), step);
      }
    }
  }
  const images = new Set(lessonSteps.map(([image]) => image));
  for (const source of Object.values(sources)) {
    for (const [, name] of source.matchAll(/!\[.*?\]\(\.\/media\/learn\/([\w-]+)\.webp\)/g)) images.add(name);
  }
  for (const name of images) {
    assert.ok(existsSync(resource(mediaRoot + name + '.webp')), name);
    assert.ok(screenshotSizes[name]?.every(size => size > 0), name);
  }
});

test('the raw, proofread and single-language subtitles match the teaching example', () => {
  const read = name => readFileSync(new URL('../public/' + mediaRoot + 'flower-' + name, import.meta.url), 'utf8').trim();
  const draft = read('draft.srt');
  const final = read('translated.srt');
  const mono = read('zh.srt');
  assert.match(draft, /bird\.\r?\n仔细看看那小红鸟/);
  assert.match(final, /bud\.\r?\n仔细看看这朵红色的小花苞。/);
  assert.doesNotMatch(final, /bird|小红鸟/);
  assert.doesNotMatch(mono, /[a-z]/i);
  const times = text => text.split(/\r?\n/).filter(line => line.includes('-->')).map(line => line.replaceAll(',', '.'));
  assert.equal(times(final).length, 3);
  for (const text of [draft, mono, read('original.srt'), read('translated.vtt'), read('original.vtt')]) {
    assert.deepEqual(times(text), times(final));
  }
  assert.match(read('translated.ass'), /Secondary,.*bud\.[\s\S]+Primary,.*小花苞/);
});

test('Grok Bot quick start offers a single self-contained setup message before webhook details', () => {
  const [guide] = searchArticles(articles, 'Grok Bot');
  assert.equal(guide.href, '#wiki/grok-bot');
  assert.equal(guide.group, '快速入门');
  const blocks = [...guide.sections[0].body.matchAll(/^```prompt\n([\s\S]+?)\n```$/gm)];
  assert.equal(blocks.length, 1);
  const prompt = blocks[0][1];
  assert.ok(prompt.includes('https://github.com/S-zhi/TranslatedSubs'));
  assert.ok(prompt.includes('site/public/' + clipSource('source').slice(2)));
  for (const path of ['docs/local-quick-start.md', 'docs/GROK_BOT.md']) {
    assert.ok(prompt.includes(path) && existsSync(new URL('../../' + path, import.meta.url)), path);
  }
  assert.match(prompt, /技能[\s\S]*视频链接[\s\S]*MP4 和 SRT/);
  assert.ok(sources['./webhook.md'].includes('](#wiki/grok-bot)'));
});

test('readers can find all integration lessons by feature name', () => {
  for (const [name, slug] of [['HTTP API', 'api'], ['插件 二次开发', 'plugins'], ['Webhook', 'webhook'],
    ['MCP', 'mcp'], ['Drive', 'drive'], ['资源清理', 'storage']]) {
    assert.equal(searchArticles(articles, name)[0]?.slug, slug, name);
  }
});
