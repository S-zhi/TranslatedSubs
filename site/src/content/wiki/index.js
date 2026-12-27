import { buildWiki } from '../../lib/wiki.js';

const sources = import.meta.glob('./*.md', { query: '?raw', import: 'default', eager: true });
export const articles = buildWiki(sources);
