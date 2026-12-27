import { Fragment, useEffect, useLayoutEffect, useRef, useState } from 'react';
import Markdown from 'markdown-to-jsx';
import {
  ArrowLeftIcon, ArrowRightIcon, ArrowUpRightIcon, BookOpenTextIcon, CaretRightIcon,
  CheckIcon, CopyIcon, DesktopIcon, DownloadSimpleIcon, FileVideoIcon, GithubLogoIcon,
  CloudArrowUpIcon, CodeIcon, HardDrivesIcon, PuzzlePieceIcon, WebhooksLogoIcon,
  InfoIcon, ListBulletsIcon, ListIcon, MagnifyingGlassIcon, MicrophoneStageIcon,
  PencilLineIcon, PlugsIcon, QuestionIcon, RobotIcon, RocketLaunchIcon, SubtitlesIcon,
  TranslateIcon, XIcon,
} from '@phosphor-icons/react';
import { REPOSITORY_URL } from '../content/site-links.js';
import { articles } from '../content/wiki/index.js';
import { lessonClips, mediaRoot } from '../content/lesson-media.js';
import LessonDemo, { WikiFigure } from './LessonDemo.jsx';
import { resolveWikiHash, searchArticles, wikiGroups, wikiHref } from '../lib/wiki.js';
import './Wiki.css';

const icons = {
  start: RocketLaunchIcon, install: DesktopIcon, models: TranslateIcon,
  import: FileVideoIcon, style: SubtitlesIcon, edit: PencilLineIcon, export: DownloadSimpleIcon,
  voice: MicrophoneStageIcon, mcp: PlugsIcon, faq: QuestionIcon,
  storage: HardDrivesIcon, drive: CloudArrowUpIcon, api: CodeIcon,
  plugins: PuzzlePieceIcon, webhook: WebhooksLogoIcon,
  'grok-bot': RobotIcon,
};

function CodeBlock({ children }) {
  const isPrompt = children?.props?.className?.split(' ').includes('language-prompt');
  const copyLabel = isPrompt ? '复制整段' : '复制代码';
  const pre = useRef(null);
  const [feedback, setFeedback] = useState('');
  useEffect(() => {
    if (!feedback) return;
    const timer = setTimeout(() => setFeedback(''), 2200);
    return () => clearTimeout(timer);
  }, [feedback]);

  async function copy() {
    try {
      await navigator.clipboard.writeText(pre.current.textContent.trimEnd());
      setFeedback('已复制');
    } catch {
      setFeedback('请手动复制');
    }
  }

  return (
    <div className={isPrompt ? 'wiki-code wiki-prompt' : 'wiki-code'}>
      <pre ref={pre} tabIndex={0}>{children}</pre>
      <button type="button" onClick={copy} aria-label={copyLabel} title={copyLabel}>
        {feedback === '已复制' ? <CheckIcon /> : <CopyIcon />}
        <span role="status">{feedback || (isPrompt ? copyLabel : '')}</span>
      </button>
    </div>
  );
}

function WikiLink({ href, children }) {
  if (href?.startsWith('#')) return <a href={href}>{children}</a>;
  if (href?.startsWith(mediaRoot)) return <a href={href} download>{children} <DownloadSimpleIcon size={14} aria-hidden="true" /></a>;
  return <a href={href} target="_blank" rel="noreferrer">{children}<ArrowUpRightIcon size={13} aria-hidden="true" /></a>;
}

function WikiImage({ src, alt }) {
  return <WikiFigure src={src} alt={alt} />;
}

function WikiNote({ children }) {
  return <blockquote><InfoIcon size={19} aria-hidden="true" />{children}</blockquote>;
}

const markdownOptions = {
  forceBlock: true,
  wrapper: Fragment,
  disableParsingRawHTML: true,
  overrides: { pre: CodeBlock, a: WikiLink, img: WikiImage, blockquote: WikiNote },
};

function WikiSidebar({ current }) {
  const [query, setQuery] = useState('');
  const [open, setOpen] = useState(false);
  const input = useRef(null);
  const menu = useRef(null);
  const nav = useRef(null);
  const searching = Boolean(query.trim());
  const results = searchArticles(articles, query);

  useLayoutEffect(() => {
    const list = nav.current;
    const active = list.querySelector('[aria-current="page"]');
    if (!active) {
      list.scrollTop = 0;
    } else if (active.offsetTop + active.offsetHeight > list.clientHeight) {
      list.scrollTop = active.offsetTop - list.clientHeight / 2;
    }
  }, [current, open, searching]);

  useEffect(() => {
    const onKey = event => {
      if (event.isComposing || event.ctrlKey || event.metaKey || event.altKey) return;
      if (event.key === '/' && event.target !== input.current) {
        event.preventDefault();
        input.current.focus();
        input.current.select();
      } else if (event.key === 'Escape' && (open || event.target === input.current)) {
        setQuery('');
        setOpen(false);
        if (open) menu.current.focus();
        else input.current.blur();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open]);

  const reset = () => {
    setQuery('');
    setOpen(false);
  };

  return (
    <aside className="wiki-sidebar">
      <div className="wiki-tools">
        <button ref={menu} type="button" className="wiki-menu" aria-expanded={open || searching}
          aria-controls="wiki-nav" onClick={() => open || searching ? reset() : setOpen(true)}>
          {open || searching ? <XIcon /> : <ListIcon />} 目录
        </button>
        <label className="wiki-search">
          <MagnifyingGlassIcon size={18} aria-hidden="true" />
          <input ref={input} type="search" placeholder="搜索文档" aria-label="搜索文档" aria-keyshortcuts="/"
            value={query} onChange={event => setQuery(event.target.value)} />
          {!query && <kbd aria-hidden="true">/</kbd>}
        </label>
      </div>
      <nav ref={nav} id="wiki-nav" className={open || searching ? 'is-open' : ''} aria-label="知识库目录">
        {searching ? (
          <>
            <p role="status">{results.length ? `找到 ${results.length} 篇文档` : '没有找到相关文档'}</p>
            {results.map(result => (
              <a key={result.slug} href={result.href} onClick={reset} className="wiki-result">
                {result.title}
                {result.section && <small>{result.section.heading}</small>}
              </a>
            ))}
            <button className="wiki-clear" type="button" onClick={() => { setQuery(''); input.current.focus(); }}>
              清除搜索
            </button>
          </>
        ) : wikiGroups.map(group => (
          <div key={group.title}>
            <p>{group.title}</p>
            {articles.filter(item => item.group === group.title).map(item => {
              const Icon = icons[item.slug] || BookOpenTextIcon;
              return (
                <a key={item.slug} href={item.href} aria-current={current === item ? 'page' : undefined} onClick={reset}>
                  <Icon size={18} aria-hidden="true" /> {item.title}
                </a>
              );
            })}
          </div>
        ))}
      </nav>
    </aside>
  );
}

function WikiContents({ article, section }) {
  const [active, setActive] = useState('');
  useEffect(() => {
    const sections = article.sections.map(item => document.getElementById(item.href.slice(1)));
    const update = () => {
      const atEnd = window.scrollY + window.innerHeight >= document.documentElement.scrollHeight - 2;
      // Near the end of a short article the selected heading may not reach the top.
      const target = sections.find(node => node.id === section?.href.slice(1));
      if (atEnd && target && target.getBoundingClientRect().top >= 90) {
        setActive(target.id);
      } else if (atEnd && window.scrollY > 0) {
        setActive(sections.at(-1).id);
      } else {
        const current = sections.findLast(node => node.getBoundingClientRect().top <= 125);
        setActive(current?.id ?? sections[0].id);
      }
    };
    update();
    window.addEventListener('scroll', update, { passive: true });
    return () => window.removeEventListener('scroll', update);
  }, [article, section]);

  return (
    <nav aria-label="本页目录" className="wiki-toc">
      <p><ListBulletsIcon size={17} aria-hidden="true" />本页目录</p>
      {article.sections.map(item => (
        <a key={item.href} href={item.href} aria-current={item.href === '#' + active ? 'location' : undefined}>
          {item.heading}
        </a>
      ))}
    </nav>
  );
}

function WikiArticle({ article }) {
  const index = articles.indexOf(article);
  const previous = articles[index - 1];
  const next = articles[index + 1];

  return (
    <article className="wiki-article">
      <div className="wiki-path">
        <a href={wikiHref()}><BookOpenTextIcon weight="duotone" size={18} aria-hidden="true" />知识库</a>
        <CaretRightIcon aria-hidden="true" />{article.group}
      </div>
      <h1>{article.title}</h1>
      <div className="wiki-lead"><Markdown options={markdownOptions}>{article.intro}</Markdown></div>
      {lessonClips[article.slug] && <LessonDemo slug={article.slug} />}
      {article.sections.map(({ href, heading, body }, i) => (
        <section key={href} id={href.slice(1)} tabIndex={-1}>
          <h2>
            <a href={href}>
              {article.slug === 'faq' ? <QuestionIcon aria-hidden="true" /> : <span aria-hidden="true">{i + 1}</span>}
              {heading}
            </a>
          </h2>
          <Markdown options={markdownOptions}>{body}</Markdown>
        </section>
      ))}
      <nav className="wiki-pages" aria-label="相邻文档">
        {previous && <a href={previous.href}><small><ArrowLeftIcon /> 上一篇</small>{previous.title}</a>}
        {next && <a href={next.href} rel="next"><small>下一篇 <ArrowRightIcon /></small>{next.title}</a>}
      </nav>
    </article>
  );
}

export default function Wiki({ hash, brand, themeToggle }) {
  const { article, section } = resolveWikiHash(articles, hash);
  const main = useRef(null);
  useLayoutEffect(() => {
    const oldTitle = document.title;
    document.title = `${article?.title || '未找到文档'} · 知识库 | TranslatedSubs`;
    const target = section && document.getElementById(section.href.slice(1));
    if (target) target.scrollIntoView({ behavior: 'instant' });
    else window.scrollTo({ top: 0, behavior: 'instant' });
    (target || main.current).focus({ preventScroll: true });
    return () => { document.title = oldTitle; };
  }, [hash, article, section]);

  return (
    <div className="wiki">
      <a className="skip-link" href="#wiki-main" onClick={event => {
        event.preventDefault();
        main.current.focus();
      }}>跳到正文</a>
      <header className="wiki-header">
        <div>
          {brand}
          <a className="wiki-home" href={wikiHref()}>Wiki</a>
          <a className="wiki-back" href="#overview"><ArrowLeftIcon size={16} />返回首页</a>
          <a className="wiki-github" href={REPOSITORY_URL} aria-label="GitHub" target="_blank" rel="noreferrer">
            <GithubLogoIcon size={22} />
          </a>
          {themeToggle}
        </div>
      </header>
      <div className="wiki-layout">
        <WikiSidebar current={article} key={hash} />
        <main id="wiki-main" ref={main} tabIndex={-1}>
          {article ? <WikiArticle article={article} key={article.slug} /> : (
            <div className="wiki-article">
              <h1>没有找到这篇文档</h1>
              <p>可以按关键词搜索，或<a href={wikiHref()}>返回知识库</a>。</p>
            </div>
          )}
        </main>
        {article && <WikiContents article={article} section={section} />}
      </div>
    </div>
  );
}
