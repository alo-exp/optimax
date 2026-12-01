// Optimax site behaviour: theme, section menu, copy buttons and the routing
// simulator. No dependencies and no network access.
(() => {
  const root = document.documentElement;
  const KEY = 'optimax-theme';
  const stored = () => { try { return localStorage.getItem(KEY); } catch { return null; } };

  // Theme
  const themeButton = document.getElementById('theme-toggle');
  const applyTheme = (theme) => {
    root.dataset.theme = theme;
    themeButton?.setAttribute('aria-label', `Switch to ${theme === 'dark' ? 'light' : 'dark'} theme`);
  };
  applyTheme(root.dataset.theme === 'dark' ? 'dark' : 'light');
  themeButton?.addEventListener('click', () => {
    const next = root.dataset.theme === 'dark' ? 'light' : 'dark';
    applyTheme(next);
    try { localStorage.setItem(KEY, next); } catch { /* the choice lasts for this page only */ }
  });
  matchMedia('(prefers-color-scheme: dark)').addEventListener('change', (event) => {
    if (!stored()) applyTheme(event.matches ? 'dark' : 'light');
  });

  // Section menu on narrow screens
  const menuButton = document.getElementById('menu-toggle');
  const nav = document.getElementById('site-nav');
  const setMenu = (open) => {
    nav.classList.toggle('open', open);
    menuButton.setAttribute('aria-expanded', String(open));
  };
  if (menuButton && nav) {
    menuButton.addEventListener('click', () => setMenu(menuButton.getAttribute('aria-expanded') !== 'true'));
    nav.addEventListener('click', (event) => { if (event.target.closest('a')) setMenu(false); });
    document.addEventListener('keydown', (event) => {
      if (event.key === 'Escape' && menuButton.getAttribute('aria-expanded') === 'true') { setMenu(false); menuButton.focus(); }
    });
    document.addEventListener('click', (event) => {
      if (!event.target.closest('.site-header')) setMenu(false);
    });
  }

  // Copy buttons
  const copyText = async (text) => {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      const area = document.createElement('textarea');
      area.value = text;
      area.setAttribute('readonly', '');
      area.style.cssText = 'position:fixed;opacity:0';
      document.body.append(area);
      area.select();
      const ok = document.execCommand('copy');
      area.remove();
      return ok;
    }
  };
  for (const button of document.querySelectorAll('button[data-copy]')) {
    let timer;
    button.addEventListener('click', async () => {
      const ok = await copyText(button.dataset.copy);
      button.textContent = ok ? 'Copied' : 'Select it';
      button.classList.toggle('done', ok);
      clearTimeout(timer);
      timer = setTimeout(() => { button.textContent = 'Copy'; button.classList.remove('done'); }, 1800);
    });
  }

  // Routing simulator. Ladders and class floors mirror skills/optimax/SKILL.md.
  const sim = document.getElementById('sim');
  if (!sim) return;
  const HOSTS = {
    claude: {
      executor: ['Haiku High', 'Haiku XHigh', 'Haiku Max', 'Sonnet High', 'Opus Medium', 'Opus High'],
      advisor: ['Opus Medium', 'Opus High', 'Opus XHigh', 'Opus Max'],
      floor: { low: 0, medium: 2, high: 3 },
    },
    codex: {
      executor: ['Terra Low', 'Terra Medium', 'Terra High', 'Sol Medium', 'Sol High', 'Sol XHigh', 'Sol Max'],
      advisor: ['Sol XHigh', 'Sol Max', 'Astra Max'],
      floor: { low: 0, medium: 1, high: 2 },
    },
  };
  const WINDOW = 5;
  const state = { host: 'claude', tier: 'low', rung: 0, scores: [] };
  const el = {
    exec: document.getElementById('exec-ladder'),
    adv: document.getElementById('adv-ladder'),
    rung: document.getElementById('sim-rung'),
    floor: document.getElementById('sim-floor'),
    slots: [...document.querySelectorAll('#sim-slots li')],
    verdict: document.getElementById('sim-verdict'),
  };
  const ladder = () => HOSTS[state.host].executor;
  const floor = () => HOSTS[state.host].floor[state.tier];
  const fill = (list, names) => list.replaceChildren(...names.map((name) => Object.assign(document.createElement('li'), { textContent: name })));

  const paint = () => {
    [...el.exec.children].forEach((item, index) => {
      item.classList.toggle('below', index < floor());
      item.classList.toggle('floor', index === floor());
      item.classList.toggle('now', index === state.rung);
      if (index === state.rung) item.setAttribute('aria-current', 'true'); else item.removeAttribute('aria-current');
    });
    el.rung.textContent = ladder()[state.rung];
    el.floor.textContent = ladder()[floor()];
    el.slots.forEach((slot, index) => {
      const score = state.scores[index];
      slot.textContent = score ?? '';
      slot.classList.toggle('filled', score !== undefined);
      slot.classList.toggle('top', score === 5);
    });
  };
  const restart = (message) => {
    state.rung = floor();
    state.scores = [];
    fill(el.exec, ladder());
    fill(el.adv, HOSTS[state.host].advisor);
    el.verdict.textContent = message;
    paint();
  };

  // The rule itself: five eligible runs, then up, down or stay.
  const decide = () => {
    const average = state.scores.reduce((sum, score) => sum + score, 0) / WINDOW;
    const shown = average.toFixed(1);
    if (average <= 4.5) {
      if (state.rung === ladder().length - 1) return `Average ${shown}. Already on the top rung, so it stays on ${ladder()[state.rung]}.`;
      state.rung += 1;
      return `Average ${shown}, which is 4.5 or less. Up one rung to ${ladder()[state.rung]}.`;
    }
    if (state.scores.every((score) => score === 5)) {
      if (state.rung === floor()) return `Five straight 5s, but ${ladder()[state.rung]} is the floor for this class. It stays.`;
      state.rung -= 1;
      return `Five straight 5s. Down one rung to ${ladder()[state.rung]}.`;
    }
    return `Average ${shown}. Above 4.5 but not five straight 5s, so it stays on ${ladder()[state.rung]}.`;
  };

  sim.addEventListener('click', (event) => {
    const scoreButton = event.target.closest('[data-score]');
    if (scoreButton) {
      if (state.scores.length === WINDOW) state.scores = [];
      state.scores.push(Number(scoreButton.dataset.score));
      const left = WINDOW - state.scores.length;
      if (left === 0) el.verdict.textContent = `${decide()} A new window of five starts now.`;
      else el.verdict.textContent = `${left} more ${left === 1 ? 'run' : 'runs'} before the controller decides.`;
      paint();
      return;
    }
    const hostButton = event.target.closest('[data-host]');
    if (hostButton) {
      state.host = hostButton.dataset.host;
      for (const button of sim.querySelectorAll('[data-host]')) button.setAttribute('aria-pressed', String(button === hostButton));
      restart('Record five scores to see the controller decide.');
    }
  });
  sim.addEventListener('change', (event) => {
    if (event.target.name !== 'tier') return;
    state.tier = event.target.value;
    restart('Record five scores to see the controller decide.');
  });
  state.tier = sim.querySelector('input[name="tier"]:checked')?.value ?? 'low';
  restart('Record five scores to see the controller decide.');
})();
