import { PLAN } from './plan.js';

const root = document.getElementById('root');
const talk = document.getElementById('talk');
const capsEl = document.getElementById('caps');
const cardsEl = document.getElementById('cards');

const THEME = PLAN.theme || {};
root.style.setProperty('--accent', THEME.accent || '#d7ff3f');
root.style.setProperty('--ink', THEME.ink || '#f5f1e8');

const clamp = (v, a = 0, b = 1) => Math.max(a, Math.min(b, v));
const easeOut = (v) => 1 - Math.pow(1 - clamp(v), 3);

const GROUPS = (PLAN.groups || []).map((group) => {
  const el = document.createElement('div');
  el.className = 'cap';
  const wordEls = [];
  (group.lines || []).forEach((line) => {
    const lineEl = document.createElement('div');
    lineEl.className = 'cl';
    line.forEach((entry) => {
      const span = document.createElement('span');
      span.className = 'cw upcoming';
      span.textContent = entry[0];
      lineEl.appendChild(span);
      wordEls.push({ el: span, start: entry[1], keyword: Boolean(entry[2]) });
    });
    el.appendChild(lineEl);
  });
  capsEl.appendChild(el);
  return { on: group.on, off: group.off, el, wordEls };
});

const CARDS = (PLAN.cards || []).map((card) => {
  const el = document.createElement('div');
  el.className = 'card';
  const kicker = document.createElement('div');
  kicker.className = 'kicker';
  kicker.textContent = card.kicker || 'ONE IDEA';
  el.appendChild(kicker);
  const head = document.createElement('div');
  head.className = 'head';
  (card.headline || []).forEach((entry) => {
    const span = document.createElement('span');
    span.className = 'w' + (entry[2] ? ' key' : '');
    span.textContent = entry[0];
    head.appendChild(span);
  });
  el.appendChild(head);
  if (card.sub && card.sub.length) {
    const sub = document.createElement('div');
    sub.className = 'sub';
    card.sub.forEach((entry) => {
      const span = document.createElement('span');
      span.className = 'w';
      span.textContent = entry[0];
      sub.appendChild(span);
    });
    el.appendChild(sub);
  }
  const meter = document.createElement('div');
  meter.className = 'meter';
  const bars = (card.meter || [0.9, 0.66, 0.42]).map((value, index) => {
    const bar = document.createElement('i');
    if (index === 2) bar.className = 'soft';
    bar.dataset.value = String(value);
    meter.appendChild(bar);
    return { el: bar, value };
  });
  el.appendChild(meter);
  cardsEl.appendChild(el);
  return { on: card.on, off: card.off, el, bars };
});

const DUR = Number(PLAN.dur || 0);
const PUNCH_ON = Number(PLAN.punchOn ?? DUR);

function renderAt(rawT) {
  const t = clamp(rawT, 0, DUR);

  // Gentle punch-in on the beat, without touching the footage colour.
  const punch = easeOut((t - PUNCH_ON) / 0.55);
  talk.style.transform = `scale(${(1 + 0.05 * punch).toFixed(4)})`;

  CARDS.forEach((card) => {
    const on = t >= card.on && t < card.off;
    card.el.style.display = on ? 'block' : 'none';
    if (!on) return;
    const a = clamp((t - card.on) / 0.45);
    const e = easeOut(a);
    card.el.style.opacity = clamp((t - card.on) / 0.2).toFixed(3);
    card.el.style.transform = `translateY(${((1 - e) * -2.6).toFixed(3)}vh)`;
    card.bars.forEach((bar, index) => {
      const grow = easeOut((t - card.on - 0.12 - index * 0.08) / 0.4);
      bar.el.style.transform = `scaleY(${(0.08 + 0.92 * grow * bar.value).toFixed(3)})`;
    });
  });

  GROUPS.forEach((group) => {
    const on = t >= group.on && t < group.off;
    group.el.style.display = on ? 'block' : 'none';
    if (!on) return;
    const appear = easeOut((t - group.on) / 0.16);
    group.el.style.opacity = (0.35 + 0.65 * appear).toFixed(3);
    group.el.style.transform = `translateY(${((1 - appear) * 1.4).toFixed(3)}vh)`;
    group.wordEls.forEach((word) => {
      const isActive = t >= word.start - 0.02 && t < word.start + 0.34;
      word.el.classList.toggle('active', isActive);
      word.el.classList.toggle('spoken', t >= word.start + 0.34);
      word.el.classList.toggle('upcoming', t < word.start - 0.02);
      const local = easeOut((t - (word.start - 0.06)) / 0.2);
      const scale = isActive ? 1.075 : 1;
      word.el.style.transform = `translateY(${((1 - local) * 0.9).toFixed(3)}vh) scale(${scale})`;
    });
  });
}

async function start() {
  try {
    await Promise.all([
      document.fonts.load('800 80px InterTight'),
      document.fonts.load('500 40px InterTight'),
      document.fonts.load('700 40px InterTight'),
    ]);
  } catch (err) {
    // Render anyway with the fallback font.
  }
  const proxy = { t: 0 };
  window.__timelines = window.__timelines || {};
  const tl = gsap.timeline({ paused: true });
  tl.to(
    proxy,
    {
      t: DUR,
      duration: DUR,
      ease: 'none',
      onUpdate: () => renderAt(proxy.t),
    },
    0,
  );
  window.__timelines['main'] = tl;
  renderAt(0);
}

renderAt(0);
start();
