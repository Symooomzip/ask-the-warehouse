// Small dependency-free charts that read their colours from the theme tokens.
// Rules (from the project's dataviz guidance): one colour per single-series chart,
// thin marks with rounded data ends on the baseline, 2px lines, a hover tooltip
// on every chart, recessive grid, text in text colours, never the series colour.

const MONTHS_SHORT = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

export function formatNumber(value, { compact = false, decimals, precision = 1 } = {}) {
  if (value === null || value === undefined || value === '') return '—';
  if (typeof value !== 'number') return String(value);
  if (compact && Math.abs(value) >= 10000) {
    return new Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: precision }).format(value);
  }
  const digits = decimals ?? (Number.isInteger(value) ? 0 : 2);
  return new Intl.NumberFormat('en-US', { maximumFractionDigits: digits, minimumFractionDigits: 0 }).format(value);
}

export function monthLabel(month) {
  return MONTHS_SHORT[Number(month) - 1] || String(month);
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function tooltip(host) {
  const tip = el('div', 'chart-tip');
  tip.setAttribute('role', 'status');
  tip.hidden = true;
  host.append(tip);
  return {
    show(html, x, y) {
      tip.replaceChildren(...html);
      tip.hidden = false;
      const box = host.getBoundingClientRect();
      const left = Math.min(Math.max(x, 8), box.width - tip.offsetWidth - 8);
      tip.style.left = `${left}px`;
      tip.style.top = `${Math.max(0, y - tip.offsetHeight - 10)}px`;
    },
    hide() { tip.hidden = true; },
  };
}

function tipLines(title, lines) {
  const head = el('strong', '', title);
  return [head, ...lines.map(([name, value, swatch]) => {
    const row = el('span', 'tip-row');
    if (swatch) { const dot = el('i', `tip-dot ${swatch}`); row.append(dot); }
    row.append(el('span', 'tip-name', name), el('b', '', value));
    return row;
  })];
}

/** Horizontal bars, one series. data: [{ label, value }]. */
export function barChart(data, { measure = 'value', format = v => formatNumber(v, { compact: true, precision: 2 }) } = {}) {
  const host = el('div', 'chart chart-bars');
  const max = Math.max(...data.map(d => Math.abs(Number(d.value) || 0)), 1);
  const tip = tooltip(host);
  data.forEach(d => {
    const row = el('div', 'hbar');
    row.tabIndex = 0;
    const label = el('span', 'hbar-label', d.label);
    label.title = d.label;
    const track = el('span', 'hbar-track');
    const fill = el('span', 'hbar-fill');
    fill.style.setProperty('--w', `${(Math.abs(Number(d.value) || 0) / max) * 100}%`);
    track.append(fill);
    row.append(label, track, el('span', 'hbar-value', format(d.value)));
    const show = () => {
      const r = row.getBoundingClientRect(), h = host.getBoundingClientRect();
      tip.show(tipLines(d.label, [[measure, formatNumber(d.value)]]), r.left - h.left + r.width / 2 - 60, r.top - h.top);
    };
    row.addEventListener('mouseenter', show);
    row.addEventListener('focus', show);
    row.addEventListener('mouseleave', () => tip.hide());
    row.addEventListener('blur', () => tip.hide());
    host.append(row);
  });
  return host;
}

function niceStep(raw) {
  const power = 10 ** Math.floor(Math.log10(raw));
  const unit = raw / power;
  return (unit <= 1 ? 1 : unit <= 2 ? 2 : unit <= 2.5 ? 2.5 : unit <= 5 ? 5 : 10) * power;
}

/**
 * Line chart with a crosshair tooltip. series: [{ name, values:[number|null], tone:'accent'|'muted' }],
 * labels: x labels (same length). Redraws on resize so text stays legible.
 */
export function lineChart(labels, series, { height = 200, format = v => formatNumber(v), compact = false } = {}) {
  const host = el('div', 'chart chart-line');
  const tip = tooltip(host);
  const ns = 'http://www.w3.org/2000/svg';
  const svgEl = (tag, attrs) => {
    const node = document.createElementNS(ns, tag);
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
    return node;
  };
  let svg;

  function draw() {
    const width = Math.max(host.clientWidth, 200);
    const pad = compact ? { l: 4, r: 4, t: 6, b: 6 } : { l: 52, r: series.length > 1 ? 56 : 18, t: 12, b: 26 };
    const all = series.flatMap(s => s.values).filter(v => v !== null && v !== undefined);
    const tickStep = niceStep(Math.max(...all, 0) / 3 || 1);
    const top = Math.ceil(Math.max(...all, 0) / tickStep) * tickStep || 1;
    const x = i => pad.l + (labels.length < 2 ? 0 : (i * (width - pad.l - pad.r)) / (labels.length - 1));
    const y = v => pad.t + (1 - v / top) * (height - pad.t - pad.b);
    svg?.remove();
    svg = svgEl('svg', { width, height, viewBox: `0 0 ${width} ${height}`, role: 'img' });
    svg.setAttribute('aria-label', series.map(s => s.name).join(' vs '));

    if (!compact) {
      for (let v = 0; v <= top + tickStep / 2; v += tickStep) {
        const gy = y(v);
        svg.append(svgEl('line', { x1: pad.l, x2: width - pad.r, y1: gy, y2: gy, class: 'grid' }));
        const t = svgEl('text', { x: pad.l - 8, y: gy + 4, class: 'axis', 'text-anchor': 'end' });
        t.textContent = formatNumber(v, { compact: true });
        svg.append(t);
      }
      const every = Math.ceil(labels.length / Math.max(2, Math.floor((width - pad.l - pad.r) / 56)));
      labels.forEach((label, i) => {
        if (i % every && i !== labels.length - 1) return;
        const t = svgEl('text', { x: x(i), y: height - 6, class: 'axis', 'text-anchor': 'middle' });
        t.textContent = label;
        svg.append(t);
      });
    }
    // Draw muted (comparison) series first so the accent line sits on top.
    [...series].sort((a, b) => (a.tone === 'muted' ? -1 : 1) - (b.tone === 'muted' ? -1 : 1)).forEach(s => {
      const pts = s.values.map((v, i) => (v === null || v === undefined ? null : [x(i), y(v)]));
      const d = pts.reduce((acc, p, i) => (p ? acc + `${acc && pts[i - 1] ? 'L' : 'M'}${p[0].toFixed(1)},${p[1].toFixed(1)}` : acc), '');
      svg.append(svgEl('path', { d, class: `line ${s.tone || 'accent'}` }));
      // Direct label at the line end (no more than a few series, ends apart).
      const last = pts.map((p, i) => [p, i]).filter(([p]) => p).pop();
      if (!compact && last && series.length > 1 && series.length <= 3) {
        const t = svgEl('text', { x: last[0][0] + 8, y: last[0][1] + 4, class: 'end-label' });
        t.textContent = s.name;
        svg.append(t);
      }
    });
    // Crosshair + markers, shown on hover.
    const cross = svgEl('line', { y1: pad.t, y2: height - pad.b, class: 'crosshair', visibility: 'hidden' });
    const dots = series.map(s => svgEl('circle', { r: 4.5, class: `dot ${s.tone || 'accent'}`, visibility: 'hidden' }));
    svg.append(cross, ...dots);
    const hit = svgEl('rect', { x: 0, y: 0, width, height, class: 'hit' });
    svg.append(hit);
    const move = event => {
      const box = svg.getBoundingClientRect();
      const px = (event.touches?.[0]?.clientX ?? event.clientX) - box.left;
      const i = Math.round(((px - pad.l) / (width - pad.l - pad.r)) * (labels.length - 1));
      const idx = Math.max(0, Math.min(labels.length - 1, i));
      cross.setAttribute('x1', x(idx)); cross.setAttribute('x2', x(idx)); cross.setAttribute('visibility', 'visible');
      series.forEach((s, k) => {
        const v = s.values[idx];
        if (v === null || v === undefined) { dots[k].setAttribute('visibility', 'hidden'); return; }
        dots[k].setAttribute('cx', x(idx)); dots[k].setAttribute('cy', y(v)); dots[k].setAttribute('visibility', 'visible');
      });
      tip.show(tipLines(labels[idx], series.map(s => [s.name, format(s.values[idx]), s.tone || 'accent'])),
        x(idx) - 60, Math.min(...series.map(s => (s.values[idx] == null ? height : y(s.values[idx])))));
    };
    const leave = () => { cross.setAttribute('visibility', 'hidden'); dots.forEach(d => d.setAttribute('visibility', 'hidden')); tip.hide(); };
    hit.addEventListener('mousemove', move);
    hit.addEventListener('touchstart', move, { passive: true });
    hit.addEventListener('touchmove', move, { passive: true });
    hit.addEventListener('mouseleave', leave);
    host.prepend(svg);
  }

  new ResizeObserver(() => draw()).observe(host);
  return host;
}

/** A legend for two or more series. items: [{ name, tone }] */
export function legend(items) {
  const box = el('div', 'chart-legend');
  items.forEach(item => {
    const entry = el('span', 'legend-item');
    entry.append(el('i', `legend-swatch ${item.tone}`), el('span', '', item.name));
    box.append(entry);
  });
  return box;
}
