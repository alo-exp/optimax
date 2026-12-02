// Docs and Help pages: fuzzy search over the section's index, the collapsible page
// list on narrow screens and the on-this-page marker. No network access: the index
// is a script the page has already loaded (window.OPTIMAX_SEARCH_INDEX).
(() => {
  // ----- Scorer: pure functions, also unit-tested in tests/search.test.js. -----
  const WEIGHTS = { title: 5, keywords: 4, headings: 2, summary: 2, body: 1 };
  const EXACT = 1; const PREFIX = 0.7; const TYPO = 0.45; const TYPO_IN_PREFIX = 0.35; const TWO_TYPOS = 0.25; const TWO_TYPOS_IN_PREFIX = 0.2;
  const WORD = /[\p{L}\p{N}]+/gu;

  // Lowercase, without diacritics: "Ālo" and "alo" are the same word.
  const normalise = (text) => String(text).normalize('NFD').replace(/\p{M}+/gu, '').toLowerCase();
  // Words with their place in the original text, so a snippet can mark them.
  const words = (text) => {
    const out = [];
    for (const m of String(text).normalize('NFC').matchAll(WORD)) out.push({ text: m[0], at: m.index, norm: normalise(m[0]) });
    return out;
  };
  const tokenise = (text) => words(text).map((word) => word.norm);

  // Damerau-Levenshtein (optimal string alignment): insert, delete, substitute, or swap two neighbours.
  // The last row of the table: row[j] is the distance from a to the first j letters of b.
  function distances(a, b) {
    let before = null;
    let previous = Array.from({ length: b.length + 1 }, (_, j) => j);
    for (let i = 1; i <= a.length; i += 1) {
      const row = [i];
      for (let j = 1; j <= b.length; j += 1) {
        const cost = a[i - 1] === b[j - 1] ? 0 : 1;
        let value = Math.min(previous[j] + 1, row[j - 1] + 1, previous[j - 1] + cost);
        if (before && i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) value = Math.min(value, before[j - 2] + 1);
        row.push(value);
      }
      before = previous;
      previous = row;
    }
    return previous;
  }
  const distance = (a, b) => (a === b ? 0 : distances(a, b)[b.length]);

  // How well a query term matches one word: 1 exact, less for a prefix, less again for a typo in the
  // whole word, less again for a typo in a word that is still being typed, 0 for no match.
  function quality(term, word) {
    if (word === term) return EXACT;
    if (word.startsWith(term)) return PREFIX;
    if (term.length < 4) return 0;
    const key = `${term} ${word}`;
    let value = remembered.get(key);
    if (value === undefined) {
      if (remembered.size >= 20000) remembered.clear();
      value = fuzzy(term, word);
      remembered.set(key, value);
    }
    return value;
  }
  // The same term meets the same words in every field and again when the result is marked: work it out once.
  const remembered = new Map();
  function fuzzy(term, word) {
    // A typo may add or drop a letter, so the term is compared with the word's prefixes that are up to
    // `reach` letters shorter or longer than it. One table over the start of the word gives them all.
    const reach = term.length >= 8 ? 2 : 1;
    const row = distances(term, word.slice(0, term.length + reach));
    const within = (edits) => {
      for (let length = Math.max(1, term.length - edits); length <= term.length + edits && length < word.length; length += 1) {
        if (row[length] <= edits) return true;
      }
      return false;
    };
    const gap = Math.abs(word.length - term.length);
    if (gap <= 1 && row[word.length] <= 1) return TYPO;
    if (within(1)) return TYPO_IN_PREFIX;
    if (reach === 2 && gap <= 2 && row[word.length] <= 2) return TWO_TYPOS;
    if (reach === 2 && within(2)) return TWO_TYPOS_IN_PREFIX;
    return 0;
  }
  const best = (term, list) => {
    let top = 0;
    for (const word of list) { top = Math.max(top, quality(term, word.norm)); if (top === EXACT) break; }
    return top;
  };

  const prepared = new WeakMap();
  function prepare(index) {
    if (!prepared.has(index)) {
      prepared.set(index, index.pages.map((page) => ({
        page,
        title: words(page.title),
        keywords: words((page.keywords ?? []).join(' ')),
        summary: words(page.summary),
        body: words(page.body),
        headings: (page.headings ?? []).map(([text, id]) => ({ text, id, words: words(text) })),
      })));
    }
    return prepared.get(index);
  }

  // Text cut into plain and matched pieces: [{ text, hit }].
  function mark(text, list, terms, from = 0, to = text.length) {
    const pieces = [];
    let at = from;
    for (const word of list) {
      if (word.at < from || word.at + word.text.length > to) continue;
      if (!terms.some((term) => quality(term, word.norm) > 0)) continue;
      if (word.at > at) pieces.push({ text: text.slice(at, word.at), hit: false });
      pieces.push({ text: word.text, hit: true });
      at = word.at + word.text.length;
    }
    if (at < to) pieces.push({ text: text.slice(at, to), hit: false });
    return pieces;
  }
  // About 160 characters around the first matched word of the body; the summary when the body has none.
  function snippet(entry, terms) {
    const body = String(entry.page.body ?? '').normalize('NFC');
    const first = entry.body.find((word) => terms.some((term) => quality(term, word.norm) > 0));
    if (!first) return mark(String(entry.page.summary ?? '').normalize('NFC'), entry.summary, terms);
    let from = Math.max(0, first.at - 60);
    if (from > 0) from = (entry.body.find((word) => word.at >= from) ?? first).at;
    let to = Math.min(body.length, from + 160);
    if (to < body.length) {
      const last = entry.body.filter((word) => word.at + word.text.length <= to).pop();
      if (last && last.at >= first.at) to = last.at + last.text.length;
    }
    const pieces = mark(body, entry.body, terms, from, to);
    if (from > 0) pieces.unshift({ text: '… ', hit: false });
    if (to < body.length) pieces.push({ text: ' …', hit: false });
    return pieces;
  }

  // Ranked results for a query. Every term must match somewhere on the page; when no page
  // has them all, the pages that match the most terms come back with partial: true.
  function search(index, query, { limit = 8 } = {}) {
    const terms = [...new Set(tokenise(query))].filter((term) => term.length >= 2);
    if (terms.length === 0) return [];
    const scored = [];
    for (const entry of prepare(index)) {
      let score = 0; let matched = 0; let inTitle = 0;
      for (const term of terms) {
        const title = best(term, entry.title);
        const heading = Math.max(0, ...entry.headings.map((h) => best(term, h.words)));
        const sum = (WEIGHTS.title * title) + (WEIGHTS.keywords * best(term, entry.keywords)) + (WEIGHTS.headings * heading)
          + (WEIGHTS.summary * best(term, entry.summary)) + (WEIGHTS.body * best(term, entry.body));
        if (sum > 0) matched += 1;
        if (title > 0) inTitle += 1;
        score += sum;
      }
      if (matched === 0) continue;
      // Link to a heading when it answers more of the query than the page title does.
      let target = null;
      for (const heading of entry.headings) {
        const qualities = terms.map((term) => best(term, heading.words));
        const count = qualities.filter((q) => q > 0).length;
        const total = qualities.reduce((a, b) => a + b, 0);
        if (count > inTitle && (!target || count > target.count || (count === target.count && total > target.total))) target = { heading, count, total };
      }
      scored.push({ entry, score, matched, target });
    }
    const complete = scored.filter((item) => item.matched === terms.length);
    const partial = complete.length === 0;
    const list = partial ? scored : complete;
    list.sort((a, b) => (b.matched - a.matched) || (b.score - a.score));
    return list.slice(0, limit).map(({ entry, score, target }) => ({
      url: entry.page.url + (target ? `#${target.heading.id}` : ''),
      title: entry.page.title,
      titleParts: mark(String(entry.page.title).normalize('NFC'), entry.title, terms),
      heading: target ? target.heading.text : '',
      headingParts: target ? mark(String(target.heading.text).normalize('NFC'), target.heading.words, terms) : [],
      group: entry.page.group ?? '',
      snippet: snippet(entry, terms),
      score,
      partial,
    }));
  }

  globalThis.OptimaxSearch = { normalise, tokenise, distance, search };
  if (typeof document === 'undefined') return;

  // ----- Page behaviour. -----
  const element = (tag, className, text) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const pieces = (node, parts) => {
    for (const part of parts) node.append(part.hit ? element('mark', '', part.text) : part.text);
    return node;
  };

  // Page list: collapsed behind a button on narrow screens.
  const side = document.getElementById('doc-side');
  const menu = document.getElementById('doc-menu-toggle');
  if (side && menu) {
    const setOpen = (open) => {
      side.classList.toggle('open', open);
      menu.setAttribute('aria-expanded', String(open));
    };
    menu.addEventListener('click', () => setOpen(!side.classList.contains('open')));
  }

  // On this page: mark the section being read.
  const tocLinks = [...document.querySelectorAll('.doc-toc a')];
  if (tocLinks.length > 0 && 'IntersectionObserver' in window) {
    const byId = new Map(tocLinks.map((link) => [decodeURIComponent(link.hash.slice(1)), link]));
    const visible = new Set();
    const headings = [...byId.keys()].map((id) => document.getElementById(id)).filter(Boolean);
    const update = () => {
      let current = headings.find((heading) => visible.has(heading));
      if (!current) current = headings.filter((heading) => heading.getBoundingClientRect().top < 120).pop();
      for (const link of tocLinks) link.classList.toggle('here', Boolean(current) && byId.get(current.id) === link);
    };
    const observer = new IntersectionObserver((entries) => {
      for (const entry of entries) { if (entry.isIntersecting) visible.add(entry.target); else visible.delete(entry.target); }
      update();
    }, { rootMargin: '-80px 0px -60% 0px' });
    headings.forEach((heading) => observer.observe(heading));
  }

  // Search.
  const box = document.getElementById('doc-search');
  const input = document.getElementById('doc-search-input');
  const index = window.OPTIMAX_SEARCH_INDEX;
  if (!box || !input || !index) return;
  const panel = document.getElementById('doc-search-panel');
  const list = document.getElementById('doc-search-list');
  const status = document.getElementById('doc-search-status');
  const { root, section, otherRoot, other } = box.dataset;
  let options = [];
  let active = -1;

  const setActive = (next) => {
    active = next;
    options.forEach((option, i) => {
      option.classList.toggle('active', i === active);
      option.setAttribute('aria-selected', String(i === active));
    });
    if (active > -1) {
      input.setAttribute('aria-activedescendant', options[active].id);
      options[active].scrollIntoView({ block: 'nearest' });
    } else {
      input.removeAttribute('aria-activedescendant');
    }
  };
  const close = () => {
    panel.hidden = true;
    input.setAttribute('aria-expanded', 'false');
    setActive(-1);
  };
  const option = (href, i) => {
    const link = element('a', 'doc-hit');
    link.href = href;
    link.id = `doc-search-option-${i}`;
    link.setAttribute('role', 'option');
    link.setAttribute('aria-selected', 'false');
    link.tabIndex = -1;
    return link;
  };
  function run() {
    const query = input.value.trim();
    if (tokenise(query).every((term) => term.length < 2)) {
      list.replaceChildren();
      status.textContent = '';
      options = [];
      close();
      return;
    }
    const results = search(index, query);
    options = results.map((result, i) => {
      const link = option(root + result.url, i);
      const title = pieces(element('span', 'doc-hit-title'), result.titleParts);
      if (result.heading) title.append(pieces(element('span', 'doc-hit-heading'), result.headingParts));
      link.append(title, pieces(element('span', 'doc-hit-text'), result.snippet), element('span', 'doc-hit-where', result.group ? `${section} · ${result.group}` : section));
      return link;
    });
    if (results.length === 0) {
      // Nothing here: offer the same search in the other section.
      const link = option(`${otherRoot}?q=${encodeURIComponent(query)}`, 0);
      link.classList.add('doc-hit--other');
      link.append(element('span', 'doc-hit-title', `Search ${other} for “${query}”`), element('span', 'doc-hit-text', `${section} has no page that matches.`));
      options = [link];
      status.textContent = `No results in ${section}. Press Enter to search ${other}.`;
    } else if (results[0].partial) {
      status.textContent = `No page has every word. ${results.length} closest ${results.length === 1 ? 'match' : 'matches'}.`;
    } else {
      status.textContent = `${results.length} ${results.length === 1 ? 'result' : 'results'}`;
    }
    list.replaceChildren(...options);
    panel.hidden = false;
    input.setAttribute('aria-expanded', 'true');
    setActive(-1);
  }

  input.addEventListener('input', run);
  input.addEventListener('focus', () => { if (options.length > 0) { panel.hidden = false; input.setAttribute('aria-expanded', 'true'); } });
  input.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') {
      if (panel.hidden) input.blur(); else close();
      return;
    }
    if (panel.hidden || options.length === 0) return;
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      const step = event.key === 'ArrowDown' ? 1 : -1;
      setActive(active === -1 ? (step === 1 ? 0 : options.length - 1) : (active + step + options.length) % options.length);
    } else if (event.key === 'Enter') {
      event.preventDefault();
      const chosen = options[Math.max(active, 0)];
      close();
      window.location.assign(chosen.href);
    }
  });
  list.addEventListener('click', (event) => { if (event.target.closest('a')) close(); });
  box.addEventListener('focusout', (event) => { if (!box.contains(event.relatedTarget)) close(); });
  document.addEventListener('pointerdown', (event) => { if (!box.contains(event.target)) close(); });
  document.addEventListener('keydown', (event) => {
    if (event.key !== '/' || event.ctrlKey || event.metaKey || event.altKey) return;
    const target = event.target;
    if (target instanceof HTMLElement && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName))) return;
    event.preventDefault();
    input.focus();
    input.select();
  });

  // Arriving from the other section's "search here instead" link.
  const asked = new URLSearchParams(window.location.search).get('q');
  if (asked) {
    input.value = asked;
    input.focus();
    run();
  }
})();
