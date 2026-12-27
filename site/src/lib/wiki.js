// Order here defines both the sidebar and the previous / next links.
export const wikiGroups = [
  { title: '快速入门', slugs: ['start', 'install', 'models', 'grok-bot'] },
  { title: '制作字幕', slugs: ['import', 'style', 'edit', 'export'] },
  { title: '配音与批处理', slugs: ['voice', 'storage', 'drive'] },
  { title: '接入与二次开发', slugs: ['api', 'mcp', 'plugins', 'webhook'] },
  { title: '排查问题', slugs: ['faq'] },
];

export function wikiHref(slug = 'start', section = 0) {
  if (section) return `#wiki/${slug}/${section}`;
  return slug === 'start' ? '#wiki' : `#wiki/${slug}`;
}

export function buildWiki(sources) {
  return wikiGroups.flatMap(group => group.slugs.map(slug => {
    const source = sources[`./${slug}.md`];
    if (!source) throw new Error(`Missing Wiki article: ${slug}.md`);
    const [intro, ...parts] = source.trim().split(/^## /m);
    const [title, ...lead] = intro.replace(/^# /, '').split('\n');
    const sections = parts.map((part, i) => {
      const [heading, ...content] = part.split('\n');
      return { heading, body: content.join('\n').trim(), href: wikiHref(slug, i + 1) };
    });
    return { slug, title, group: group.title, intro: lead.join('\n').trim(), sections, href: wikiHref(slug) };
  }));
}

export function resolveWikiHash(articles, hash) {
  const [, slug, number] = hash.split('/');
  const article = articles.find(item => item.slug === (slug || 'start'));
  return { article, section: article?.sections[Number(number) - 1] };
}

// Prefer an article title over a passing mention. Link body matches to the relevant section.
export function searchArticles(articles, query) {
  const terms = query.toLowerCase().trim().split(/\s+/);
  if (!terms[0]) return [];
  const matches = text => terms.every(term => text.toLowerCase().includes(term));
  return articles.flatMap(article => {
    if (matches(article.title)) return [{ ...article, rank: 0 }];
    const heading = article.sections.find(item => matches(item.heading));
    const section = heading || article.sections.find(item =>
      matches([article.title, item.heading, item.body.replace(/\]\([^)]+\)/g, ']')].join(' ')),
    );
    if (section) return [{ ...article, section, href: section.href, rank: heading ? 1 : 2 }];
    return matches(article.intro) ? [{ ...article, rank: 2 }] : [];
  }).sort((a, b) => a.rank - b.rank);
}
