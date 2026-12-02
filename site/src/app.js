// Optimax site behaviour: theme, section menu, copy buttons, the layered
// hero (scroll depth and pointer parallax) and the routing simulator.
// No dependencies and no network access.
(() => {
  const root = document.documentElement;
  const KEY = 'optimax-theme';
  const reduce = matchMedia('(prefers-reduced-motion: reduce)');
  const stored = () => { try { return localStorage.getItem(KEY); } catch { return null; } };

  // Theme. theme-init.js has already set data-theme before first paint.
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
  if (menuButton && nav) {
    const isOpen = () => menuButton.getAttribute('aria-expanded') === 'true';
    const setMenu = (open) => {
      nav.classList.toggle('is-open', open);
      menuButton.setAttribute('aria-expanded', String(open));
    };
    menuButton.addEventListener('click', () => setMenu(!isOpen()));
    nav.addEventListener('click', (event) => { if (event.target.closest('a')) setMenu(false); });
    document.addEventListener('keydown', (event) => {
      if (event.key === 'Escape' && isOpen()) { setMenu(false); menuButton.focus(); }
    });
    document.addEventListener('click', (event) => {
      if (isOpen() && !event.target.closest('.site-header')) setMenu(false);
    });
    // Growing past the breakpoint puts the links back in the bar; forget the open state.
    matchMedia('(min-width: 941px)').addEventListener('change', (event) => { if (event.matches) setMenu(false); });
  }

  // Copy buttons
  const copyText = async (text) => {
    try { await navigator.clipboard.writeText(text); return true; }
    catch {
      const area = document.createElement('textarea');
      area.value = text; area.setAttribute('readonly', ''); area.style.cssText = 'position:fixed;opacity:0';
      document.body.append(area); area.select();
      let ok = false;
      try { ok = document.execCommand('copy'); } catch { ok = false; }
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

  // Depth: the stack opens as you leave it, the ambient light changes per layer,
  // and the gauge tracks how far down you are. Transform and opacity only.
  // The gauge counts four layers (application, kernel, resources, agent host);
  // the ambient light has three fields, so it runs on the three page strata.
  const hero = document.getElementById('top');
  const spread = document.getElementById('spread');
  const tilt = document.getElementById('tilt');
  const fill = document.getElementById('gauge-fill');
  const gaugeLinks = [...document.querySelectorAll('.gauge a')];
  const amb = [...document.querySelectorAll('.ambient i')];
  const byId = (ids) => ids.map((id) => document.getElementById(id));
  const gaugeStops = [...byId(['top', 'layer-kernel', 'layer-resources', 'layer-host']), document.querySelector('.site-footer')];
  const lightStops = byId(['top', 'layer-kernel', 'layer-resources', 'layer-host']);
  const clamp = (v, a = 0, b = 1) => Math.min(b, Math.max(a, v));
  let ticking = false;
  let activeLayer = -1;

  const onScroll = () => {
    ticking = false;
    const y = window.scrollY;
    const mid = y + innerHeight * 0.5;
    // How many layers deep the middle of the viewport is, as a fraction.
    const depthThrough = (stops) => {
      const tops = stops.map((el) => el.getBoundingClientRect().top + y);
      let sum = 0;
      for (let i = 0; i < tops.length - 1; i += 1) sum += clamp((mid - tops[i]) / Math.max(1, tops[i + 1] - tops[i]));
      return sum;
    };
    const gaugeDepth = depthThrough(gaugeStops);
    const depth = depthThrough(lightStops);
    const layer = Math.min(gaugeLinks.length - 1, Math.floor(gaugeDepth));
    if (layer !== activeLayer) {
      activeLayer = layer;
      gaugeLinks.forEach((link, index) => { if (index === layer) link.setAttribute('aria-current', 'true'); else link.removeAttribute('aria-current'); });
    }
    if (reduce.matches) return;
    fill.style.transform = `scaleY(${(gaugeDepth / gaugeLinks.length).toFixed(4)})`;
    const k = clamp(1 - Math.abs(depth - 1.5) / 0.9);
    const r = clamp((depth - 1.7) / 0.6) * clamp((3.4 - depth) / 0.5);
    amb[0].style.opacity = clamp(1 - depth / 1.1).toFixed(3);
    amb[1].style.opacity = k.toFixed(3);
    amb[2].style.opacity = r.toFixed(3);
    const h = clamp(y / Math.max(1, hero.offsetHeight));
    if (h < 1) spread.style.transform = `scale3d(1, 1, ${(1 + h * 0.42).toFixed(4)})`;
  };
  const requestScroll = () => { if (!ticking) { ticking = true; requestAnimationFrame(onScroll); } };
  addEventListener('scroll', requestScroll, { passive: true });
  addEventListener('resize', requestScroll);
  onScroll();

  // Pointer parallax on the stack, eased so it never snaps.
  if (matchMedia('(hover: hover) and (pointer: fine)').matches) {
    let tx = 0, ty = 0, cx = 0, cy = 0, running = false;
    const step = () => {
      cx += (tx - cx) * 0.06; cy += (ty - cy) * 0.06;
      tilt.style.transform = `rotateX(${(-cy * 5).toFixed(3)}deg) rotateY(${(cx * 7).toFixed(3)}deg)`;
      if (Math.abs(tx - cx) + Math.abs(ty - cy) > 0.0015) requestAnimationFrame(step); else running = false;
    };
    const aim = (x, y) => { tx = x; ty = y; if (!running && !reduce.matches) { running = true; requestAnimationFrame(step); } };
    hero.addEventListener('pointermove', (event) => aim(event.clientX / innerWidth - 0.5, event.clientY / innerHeight - 0.5));
    hero.addEventListener('pointerleave', () => aim(0, 0));
  }

  // Routing simulator. Ladders and class floors mirror skills/optimax/SKILL.md.
  const sim = document.getElementById('sim');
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
  const fillList = (list, names) => list.replaceChildren(...names.map((name, index) => {
    const item = Object.assign(document.createElement('li'), { textContent: name });
    item.style.setProperty('--i', index);
    return item;
  }));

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
    fillList(el.exec, ladder());
    fillList(el.adv, HOSTS[state.host].advisor);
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
