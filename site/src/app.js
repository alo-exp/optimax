// Behaviour for the Optimax page: theme toggle, section menu, diagram replay,
// install tabs, copy buttons and the routing simulator. No network access.
(() => {
  const root = document.documentElement;

  // Theme. theme-init.js has already set data-theme before first paint.
  const THEME_KEY = 'optimax-theme';
  const themeToggle = document.getElementById('theme-toggle');
  if (themeToggle) {
    const current = () => (root.dataset.theme === 'dark' ? 'dark' : 'light');
    const label = () => themeToggle.setAttribute('aria-label', `Switch to ${current() === 'dark' ? 'light' : 'dark'} theme`);
    themeToggle.addEventListener('click', () => {
      const next = current() === 'dark' ? 'light' : 'dark';
      root.dataset.theme = next;
      try { localStorage.setItem(THEME_KEY, next); } catch (error) { /* storage unavailable */ }
      label();
    });
    label();
  }

  // Section menu on narrow screens.
  const menuToggle = document.getElementById('menu-toggle');
  const nav = document.getElementById('site-nav');
  if (menuToggle && nav) {
    const wide = matchMedia('(min-width: 1281px)');
    const isOpen = () => nav.classList.contains('open');
    const setMenu = (open) => {
      nav.classList.toggle('open', open);
      menuToggle.setAttribute('aria-expanded', String(open));
      menuToggle.setAttribute('aria-label', open ? 'Close menu' : 'Open menu');
      document.body.style.overflow = open ? 'hidden' : '';
    };
    menuToggle.addEventListener('click', () => setMenu(!isOpen()));
    nav.addEventListener('click', (event) => { if (event.target.closest('a')) setMenu(false); });
    document.addEventListener('keydown', (event) => {
      if (event.key === 'Escape' && isOpen()) { setMenu(false); menuToggle.focus(); }
    });
    wide.addEventListener('change', () => { if (wide.matches && isOpen()) setMenu(false); });
  }

  // Layer diagram: the pulses run twice on load, and again on hover.
  const scene = document.getElementById('scene');
  if (scene) {
    scene.addEventListener('mouseenter', () => {
      scene.classList.remove('run');
      void scene.offsetWidth;
      scene.classList.add('run');
    });
  }

  // Install tabs.
  const tabs = [...document.querySelectorAll('[role="tab"]')];
  const pick = (tab, focus) => {
    for (const other of tabs) {
      const on = other === tab;
      other.setAttribute('aria-selected', String(on));
      other.tabIndex = on ? 0 : -1;
      document.getElementById(other.getAttribute('aria-controls')).hidden = !on;
    }
    if (focus) tab.focus();
  };
  tabs.forEach((tab, i) => {
    tab.addEventListener('click', () => pick(tab));
    tab.addEventListener('keydown', (event) => {
      if (event.key !== 'ArrowRight' && event.key !== 'ArrowLeft') return;
      event.preventDefault();
      pick(tabs[(i + (event.key === 'ArrowRight' ? 1 : tabs.length - 1)) % tabs.length], true);
    });
  });

  // Copy buttons.
  document.addEventListener('click', (event) => {
    const button = event.target.closest('[data-copy]');
    if (!button || !navigator.clipboard) return;
    navigator.clipboard.writeText(button.dataset.copy).then(() => {
      button.textContent = 'Copied';
      button.classList.add('done');
      setTimeout(() => { button.textContent = 'Copy'; button.classList.remove('done'); }, 1600);
    }, () => { /* permission denied: leave the button as it is */ });
  });

  // Routing simulator: the documented five-run rule.
  const sim = document.getElementById('sim');
  if (!sim) return;
  const LADDERS = {
    claude: ['Haiku High', 'Haiku XHigh', 'Haiku Max', 'Sonnet High', 'Opus Medium', 'Opus High', 'Fable Medium', 'Opus XHigh', 'Fable High'],
    codex: ['Terra Low', 'Terra Medium', 'Terra High', 'Sol Medium', 'Sol High', 'Sol Max'],
  };
  const FLOORS = { claude: { low: 0, medium: 2, high: 3 }, codex: { low: 0, medium: 1, high: 2 } };
  const START = 'Score five runs to see the next rung.';
  const ladder = document.getElementById('sim-ladder');
  const slots = [...document.querySelectorAll('#sim-slots span')];
  const verdict = document.getElementById('sim-verdict');
  const state = { host: 'claude', tier: sim.querySelector('input[name="sim-tier"]:checked')?.value ?? 'low', rung: 0, runs: [] };
  const floor = () => FLOORS[state.host][state.tier];
  const element = (tag, text, className) => {
    const node = document.createElement(tag);
    node.textContent = text;
    if (className) node.className = className;
    return node;
  };

  function draw() {
    const rungs = LADDERS[state.host];
    const base = floor();
    ladder.replaceChildren(...rungs.map((name, i) => {
      const item = document.createElement('li');
      const label = element('span', name);
      item.append(label);
      let tag = '';
      if (i === state.rung) {
        item.className = 'current';
        item.setAttribute('aria-current', 'true');
        label.id = 'sim-rung';
        tag = i === base ? 'current, floor' : 'current';
      } else if (i === base) {
        item.className = 'floor';
        tag = 'floor';
      } else if (i < base) {
        item.className = 'below';
      }
      if (tag) item.append(element('em', tag));
      return item;
    }));
    slots.forEach((slot, i) => {
      const value = state.runs[i];
      slot.textContent = value === undefined ? '' : value;
      slot.classList.toggle('filled', value !== undefined);
    });
  }
  // A verdict is a bold lead, then plain text, with an optional accented move.
  const say = (lead, ...parts) => {
    verdict.replaceChildren(...(lead ? [element('b', lead), ' '] : []), ...parts);
  };
  function reset() {
    state.rung = floor();
    state.runs = [];
    draw();
    say('', START);
  }

  document.getElementById('sim-scores').addEventListener('click', (event) => {
    const button = event.target.closest('[data-score]');
    if (!button) return;
    if (state.runs.length >= 5) state.runs.shift();
    state.runs.push(Number(button.dataset.score));
    const left = 5 - state.runs.length;
    const rungs = LADDERS[state.host];
    if (left > 0) {
      draw();
      say('', `${left} more ${left === 1 ? 'score' : 'scores'} to go.`);
      return;
    }
    const sum = state.runs.reduce((a, b) => a + b, 0);
    const average = `Average ${(sum / 5).toFixed(1)}.`;
    if (state.runs.every((value) => value === 5)) {
      if (state.rung > floor()) {
        state.rung -= 1;
        state.runs = [];
        say('Five straight 5s.', 'A lower rung may do this just as well, so the next task of this class ', element('span', `moves down to ${rungs[state.rung]}`, 'down'), '.');
      } else {
        say('Five straight 5s.', `${rungs[state.rung]} is the floor for this class, so the next task stays on it.`);
      }
    } else if (sum / 5 <= 4.5) {
      if (state.rung < rungs.length - 1) {
        state.rung += 1;
        state.runs = [];
        say(average, 'At 4.5 or less this rung is not holding up, so the next task ', element('span', `moves up to ${rungs[state.rung]}`, 'up'), '.');
      } else {
        say(average, `${rungs[state.rung]} is the top rung, so the next task stays on it. Improve the task breakdown, inputs or verification.`);
      }
    } else {
      say(average, `Above 4.5 but not five straight 5s, so the next task stays on ${rungs[state.rung]}.`);
    }
    draw();
  });
  sim.addEventListener('click', (event) => {
    const button = event.target.closest('[data-host]');
    if (!button) return;
    state.host = button.dataset.host;
    for (const other of button.parentNode.children) other.setAttribute('aria-pressed', String(other === button));
    reset();
  });
  sim.addEventListener('change', (event) => {
    if (event.target.name !== 'sim-tier') return;
    state.tier = event.target.value;
    reset();
  });
  document.getElementById('sim-reset').addEventListener('click', reset);
  reset();
})();
