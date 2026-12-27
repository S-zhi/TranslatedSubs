import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

// 这些断言守住“关闭构建真的干净”这条不变量。build-flags.js 只能在 Vite 里
// 导入（它导出的是被 define 替换的裸标识符），所以这里读源码文本而不是
// import 模块 —— 与 web/__tests__/trial-token.test.mjs 的做法一致。
const read = (path) => readFileSync(new URL(path, import.meta.url), 'utf8');

const app = read('../src/App.jsx');
const getStarted = read('../src/components/GetStartedSection.jsx');
const siteLinks = read('../src/content/site-links.js');
const buildFlags = read('../src/lib/build-flags.js');

test('build-flags exports the define identifier directly so Rollup can fold it', () => {
  // 任何 typeof 守卫 / 三元包装都会让 Rollup 看到普通变量，死代码消除失效。
  assert.match(buildFlags, /export const CLOUD_TRIAL_ENABLED = __CLOUD_TRIAL_ENABLED__;/);
  assert.match(buildFlags, /export const CLOUD_TRIAL_PAUSED = __CLOUD_TRIAL_PAUSED__;/);
  assert.doesNotMatch(buildFlags, /typeof\s+__CLOUD_TRIAL_ENABLED__/);
});

test('the hero offers a local guide and an explanation while trials are paused', () => {
  assert.match(app, /\{CLOUD_TRIAL_ENABLED \? \(\s*<TrialAction reducedMotion=\{reducedMotion\} \/>/);
  assert.match(app, /href=\{GUIDE\}[^>]*>\s*\{CLOUD_TRIAL_PAUSED \? '本地部署指南' : '开始使用'\}/);
  assert.match(app, /\(CLOUD_TRIAL_ENABLED \|\| CLOUD_TRIAL_PAUSED\) && \(\s*<a\s+className="hero__cloud-guide"\s+href="#cloud-start"/);
  assert.match(app, /免费云服务已暂停/);

  // 开始使用区：开启时用带试用的包装组件，关闭时用纯部署版本。
  assert.match(app, /\{CLOUD_TRIAL_ENABLED \? <GetStartedSectionWithTrial \/> : <GetStartedSection \/>\}/);

  // 关闭构建不得引入任何无条件触发的试用副作用。
  assert.doesNotMatch(app, /^\s*useCloudTrial\(/m);
  assert.doesNotMatch(app, /^\s*const trial = /m);
});

test('the hero and trial panel share one controller for the whole page', () => {
  const slot = read('../src/components/CloudTrialSlot.jsx');
  assert.match(app, /const TrialScope = CLOUD_TRIAL_ENABLED \? CloudTrialProvider : Fragment;/);
  assert.match(app, /return <TrialScope>\{content\}<\/TrialScope>;/);
  assert.equal((slot.match(/useCloudTrial\(\)/g) || []).length, 1);
  assert.equal((slot.match(/useContext\(CloudTrialContext\)/g) || []).length, 2);
});

test('GetStartedSection only renders the trial panel and copy behind the flag', () => {
  assert.match(getStarted, /\{CLOUD_TRIAL_ENABLED && <CloudQuickStart /);
  assert.match(
    getStarted,
    /\{CLOUD_TRIAL_ENABLED \? '先在云端体验，再选择自己的部署方式。' : '自行部署，或和我们聊聊你的使用场景。'\}/,
  );
  // 试用面板必须是静态 import：动态 import() 会在摇树前建立 chunk，
  // 关闭构建仍会留下孤儿产物。
  assert.match(getStarted, /^import CloudQuickStart from '\.\/CloudQuickStart\.jsx';$/m);
  assert.doesNotMatch(getStarted, /import\(/);
});

test('the pause notice explains the reason and keeps local deployment available', () => {
  const notice = getStarted.match(/CLOUD_TRIAL_PAUSED && \(\s*(<aside[\s\S]*?<\/aside>)/)?.[1];
  assert.ok(notice);
  assert.match(notice, /id="cloud-start"/);
  assert.match(notice, /InterBox 即将下线，我们目前无法提供免费云服务/);
  assert.match(notice, /如果今后条件允许，我们会尽力恢复这项服务/);
  assert.match(notice, /href=\{GUIDE_URL\}/);
  assert.doesNotMatch(notice, /<button|<CloudQuickStart/);
});

test('the footer links to the notice or trial only when present', () => {
  assert.match(siteLinks, /const cloudTrialLinks = CLOUD_TRIAL_ENABLED \|\| CLOUD_TRIAL_PAUSED/);
  assert.match(siteLinks, /CLOUD_TRIAL_PAUSED \? '免费云服务说明' : '云端试用', href: '#cloud-start'/);
  assert.match(siteLinks, /\.\.\.cloudTrialLinks/);
});

test('the build scripts make both states explicit and discoverable', () => {
  const pkg = JSON.parse(read('../package.json'));
  assert.equal(pkg.scripts.build, 'vite build');
  assert.equal(pkg.scripts['build:no-trial'], 'SUBTRANS_ENABLE_CLOUD_TRIAL=0 vite build');
});

test('Vite pauses the official trial and omits both trial and notice for self-hosting', async (t) => {
  const initial = process.env.SUBTRANS_ENABLE_CLOUD_TRIAL;
  t.after(() => {
    if (initial === undefined) delete process.env.SUBTRANS_ENABLE_CLOUD_TRIAL;
    else process.env.SUBTRANS_ENABLE_CLOUD_TRIAL = initial;
  });
  for (const value of [undefined, '1', '0']) {
    if (value === undefined) delete process.env.SUBTRANS_ENABLE_CLOUD_TRIAL;
    else process.env.SUBTRANS_ENABLE_CLOUD_TRIAL = value;
    const { default: config } = await import('../vite.config.js?trial=' + value);
    assert.equal(config.define.__CLOUD_TRIAL_ENABLED__, false);
    assert.equal(config.define.__CLOUD_TRIAL_PAUSED__, value !== '0');
  }
});
