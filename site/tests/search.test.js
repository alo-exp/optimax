// The fuzzy scorer that ships to the browser in src/docs.js, tested as a pure function.
import assert from 'node:assert/strict';
import { describe, test } from 'node:test';
import '../src/docs.js';

const { normalise, tokenise, distance, search } = globalThis.OptimaxSearch;
const page = (url, fields) => ({ url, title: '', summary: '', group: '', keywords: [], headings: [], body: '', ...fields });
const INDEX = {
  section: 'help',
  pages: [
    page('install/', { title: 'Install Optimax', summary: 'Add the plugin from the marketplace.', group: 'Getting started', keywords: ['install', 'marketplace', 'setup'], headings: [['Claude Code', 'claude-code'], ['Codex', 'codex']], body: 'Run the install command. Then restart the session so the controller loads.' }),
    page('controller/', { title: 'The controller', summary: 'How routing decisions are made.', group: 'Concepts', keywords: ['ladder', 'escalation', 'rungs'], headings: [['Five scores', 'five-scores']], body: 'The controller reads five scores before it moves.' }),
    page('labs/', { title: 'About Ālo Labs', summary: 'Who builds it.', keywords: ['company', 'credits', 'team'], body: 'Built in the open.' }),
    page('cars/', { title: 'Car pool', summary: 'Nothing about felines.', keywords: ['car', 'pool', 'ride'], body: 'A car.' }),
  ],
};
const urls = (query, index = INDEX) => search(index, query).map((r) => r.url);

describe('normalising and tokenising', () => {
  test('lowercases and strips diacritics', () => {
    assert.equal(normalise('Ālo LABS'), 'alo labs');
    assert.deepEqual(tokenise('Install, Optimax: résumé-2!'), ['install', 'optimax', 'resume', '2']);
  });
  test('Damerau-Levenshtein counts a swap of neighbours as one edit', () => {
    assert.equal(distance('install', 'install'), 0);
    assert.equal(distance('instoll', 'install'), 1);
    assert.equal(distance('isntall', 'install'), 1);
    assert.equal(distance('instal', 'install'), 1);
    assert.equal(distance('kitten', 'sitting'), 3);
  });
});

describe('search', () => {
  test('exact word', () => assert.equal(urls('install')[0], 'install/'));
  test('prefix', () => assert.equal(urls('inst')[0], 'install/'));
  test('one typo in a word of four or more letters', () => {
    assert.equal(urls('instoll')[0], 'install/');
    assert.equal(urls('controler')[0], 'controller/');
  });
  test('two neighbouring letters swapped', () => assert.equal(urls('isntall')[0], 'install/'));
  test('short words are not matched fuzzily', () => assert.deepEqual(urls('cat'), []));
  test('diacritics in the content match a plain query, and the other way round', () => {
    assert.equal(urls('alo')[0], 'labs/');
    assert.equal(urls('Ālo')[0], 'labs/');
  });
  test('no match gives an empty list, and so does an empty query', () => {
    assert.deepEqual(urls('qqqqzzzz'), []);
    assert.deepEqual(urls('   '), []);
    assert.deepEqual(urls('x'), [], 'a single letter is too little to search for');
  });

  test('fields weigh title, then keywords, then headings and summary, then body', () => {
    const index = { section: 'docs', pages: [
      page('body/', { title: 'One', body: 'About routing here.' }),
      page('heading/', { title: 'Two', headings: [['Routing', 'routing']] }),
      page('keyword/', { title: 'Three', keywords: ['routing'] }),
      page('title/', { title: 'Routing' }),
      page('summary/', { title: 'Four', summary: 'On routing.' }),
    ] };
    const order = urls('routing', index);
    assert.deepEqual(order.slice(0, 2), ['title/', 'keyword/']);
    assert.deepEqual(order.slice(2, 4).sort(), ['heading/#routing', 'summary/']);
    assert.equal(order[4], 'body/');
    const scores = search(index, 'routing').map((r) => r.score);
    assert.deepEqual(scores, [5, 4, 2, 2, 1]);
  });
  test('an exact match outranks a prefix match, which outranks a typo', () => {
    const index = { section: 'docs', pages: [
      page('typo/', { title: 'Lader' }), page('prefix/', { title: 'Laddering' }), page('exact/', { title: 'Ladder' }),
    ] };
    assert.deepEqual(urls('ladder', index), ['exact/', 'prefix/', 'typo/']);
  });

  test('every term must match; when no page has them all, the best partial matches come back marked', () => {
    const both = search(INDEX, 'controller scores');
    assert.deepEqual(both.map((r) => r.url), ['controller/']);
    assert.equal(both[0].partial, false);
    const partial = search(INDEX, 'install qqqqzzzz');
    assert.equal(partial[0].url.split('#')[0], 'install/');
    assert.equal(partial[0].partial, true);
  });

  test('a match in a heading links to that heading', () => {
    const [hit] = search(INDEX, 'codex');
    assert.equal(hit.url, 'install/#codex');
    assert.equal(hit.title, 'Install Optimax');
    assert.equal(hit.heading, 'Codex');
    assert.equal(hit.group, 'Getting started');
    assert.equal(search(INDEX, 'install')[0].url, 'install/', 'a title match links to the page');
  });

  test('the snippet marks the matched words and keeps the text intact', () => {
    const [hit] = search(INDEX, 'restrat');
    assert.equal(hit.url, 'install/');
    assert.deepEqual(hit.snippet.filter((s) => s.hit).map((s) => s.text), ['restart']);
    assert.ok(hit.snippet.map((s) => s.text).join('').includes('Then restart the session'));
    const [summary] = search(INDEX, 'marketplace');
    assert.deepEqual(summary.snippet.filter((s) => s.hit).map((s) => s.text), ['marketplace']);
  });

  test('limits the list', () => {
    const many = { section: 'docs', pages: Array.from({ length: 30 }, (_, i) => page(`p${i}/`, { title: `Routing ${i}` })) };
    assert.equal(search(many, 'routing').length, 8);
    assert.equal(search(many, 'routing', { limit: 3 }).length, 3);
  });
});
