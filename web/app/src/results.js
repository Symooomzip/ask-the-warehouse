// Turns a query result into something easy to read: headline numbers for a
// single row, a line chart for a time series, bars for a ranking, and a
// sortable table with a CSV download for everything.
import { barChart, formatNumber, lineChart, monthLabel } from './charts.js';

const TIME_COLUMN = /^(year|annee|année|quarter|trimestre|month|mois|month_name|date|day|jour|week|semaine|yr|mon|period|periode|ym|year_month)$/i;
const ID_COLUMN = /(^|_)id$/i;
// A total only makes sense for sums and counts, not for averages, prices or rates.
const ADDITIVE = /sum|total|amount|sales|revenue|count|qty|quantity|orders|nombre|montant|chiffre|ventes/i;
const NOT_ADDITIVE = /avg|average|mean|moyen|rate|ratio|pct|percent|share|price|prix|discount|remise/i;

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

export function humanize(name) {
  const text = String(name).replace(/^(sum|total|avg|count)\((.*)\)$/i, '$1 $2').replace(/[_.()]+/g, ' ').trim();
  return text.charAt(0).toUpperCase() + text.slice(1);
}

function isNumeric(rows, i) {
  let seen = false;
  for (const row of rows) {
    if (row[i] === null || row[i] === undefined) continue;
    if (typeof row[i] !== 'number') return false;
    seen = true;
  }
  return seen;
}

/** Decide how a result should be shown. Exported for tests. */
export function analyse(columns, rows) {
  const numeric = columns.map((_, i) => isNumeric(rows, i));
  const timeLike = columns.map((name, i) =>
    TIME_COLUMN.test(name) || (!numeric[i] && rows.length > 1 && rows.every(r => /^\d{4}(-\d{2}){0,2}$/.test(String(r[i])))));
  // Measures: numeric columns that are not time parts or IDs.
  const measures = columns.map((name, i) => i).filter(i => numeric[i] && !timeLike[i] && !ID_COLUMN.test(columns[i]));
  const labels = columns.map((_, i) => i).filter(i => !measures.includes(i));
  if (!rows.length) return { kind: 'empty' };
  if (rows.length === 1 && measures.length && measures.length <= 4) return { kind: 'stats', measures, labels };
  if (!measures.length) return { kind: 'table', measures, labels };
  // No label column (the SQL forgot one): number the rows rather than hide the chart.
  if (!labels.length) return { kind: 'bars', measure: measures.at(-1), measures, labels, numbered: true };
  const measure = measures.at(-1);
  const time = labels.length && labels.every(i => timeLike[i]) && rows.length >= 3;
  return { kind: time ? 'line' : 'bars', measure, measures, labels };
}

function labelFor(columns, row, labels, index) {
  if (!labels.length) return `Row ${index + 1}`;
  return labels.map(i => {
    const name = columns[i].toLowerCase();
    if ((name === 'month' || name === 'mois') && typeof row[i] === 'number') return monthLabel(row[i]);
    return row[i] === null ? 'NULL' : String(row[i]);
  }).join(' · ');
}

function statTiles(columns, row, { measures, labels }) {
  const box = el('div', 'stat-tiles');
  if (labels.length) box.append(el('p', 'stat-context', labels.map(i => `${humanize(columns[i])}: ${row[i]}`).join(' · ')));
  measures.forEach(i => {
    const tile = el('div', 'stat-tile');
    tile.append(el('small', '', humanize(columns[i])), el('strong', '', formatNumber(row[i])));
    box.append(tile);
  });
  return box;
}

function summary(columns, rows, plan) {
  const values = rows.map(r => r[plan.measure]).filter(v => typeof v === 'number');
  if (!values.length) return null;
  const total = values.reduce((a, b) => a + b, 0);
  const top = rows.reduce((best, r) => (typeof r[plan.measure] === 'number' && r[plan.measure] > (best?.[plan.measure] ?? -Infinity) ? r : best), null);
  const name = columns[plan.measure];
  const additive = !NOT_ADDITIVE.test(name) && (ADDITIVE.test(name) || values.every(Number.isInteger));
  const facts = [
    ['Rows', formatNumber(rows.length)],
    ...(additive ? [['Total', formatNumber(total, { compact: true })]] : []),
    ['Average', formatNumber(total / values.length, { compact: true, decimals: 2 })],
    ['Highest', `${labelFor(columns, top, plan.labels, rows.indexOf(top))} · ${formatNumber(top[plan.measure], { compact: true })}`],
  ];
  const box = el('dl', 'result-summary');
  box.style.setProperty('--facts', facts.length);
  facts.forEach(([name, value]) => {
    const item = el('div');
    item.append(el('dt', '', name), el('dd', '', value));
    box.append(item);
  });
  return box;
}

function toCsv(columns, rows) {
  const quote = value => {
    if (value === null || value === undefined) return '';
    const text = String(value);
    return /[",\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
  };
  return [columns, ...rows].map(row => row.map(quote).join(',')).join('\n');
}

function sortableTable(columns, rows, plan) {
  const table = el('table', 'result-table');
  const thead = el('thead');
  const header = el('tr');
  const tbody = el('tbody');
  const numeric = columns.map((_, i) => isNumeric(rows, i));
  const max = plan.measure !== undefined ? Math.max(...rows.map(r => Math.abs(Number(r[plan.measure]) || 0)), 1) : 1;
  let order = rows.map((_, i) => i);
  let sortBy = -1;
  let direction = 1;

  function fill() {
    tbody.replaceChildren(...order.map(index => {
      const tr = el('tr');
      rows[index].forEach((value, i) => {
        const td = el('td', numeric[i] ? 'num' : '');
        td.textContent = value === null || value === undefined ? 'NULL' : numeric[i] && !/(_id|^id|^year|^annee)$/i.test(columns[i]) ? formatNumber(value) : String(value);
        if (i === plan.measure && typeof value === 'number') {
          td.classList.add('measure');
          td.style.setProperty('--w', `${(Math.abs(value) / max) * 100}%`);
        }
        tr.append(td);
      });
      return tr;
    }));
  }

  columns.forEach((name, i) => {
    const th = el('th', numeric[i] ? 'num' : '');
    th.scope = 'col';
    th.setAttribute('aria-sort', 'none');
    const button = el('button', 'sort', name);
    button.type = 'button';
    button.title = `Sort by ${name}`;
    button.addEventListener('click', () => {
      direction = sortBy === i ? -direction : (numeric[i] ? -1 : 1);
      sortBy = i;
      order = rows.map((_, k) => k).sort((a, b) => {
        const x = rows[a][i], y = rows[b][i];
        if (x === y) return 0;
        if (x === null) return 1;
        if (y === null) return -1;
        return (x < y ? -1 : 1) * direction;
      });
      header.querySelectorAll('th').forEach((cell, k) =>
        cell.setAttribute('aria-sort', k === i ? (direction === 1 ? 'ascending' : 'descending') : 'none'));
      fill();
    });
    th.append(button);
    header.append(th);
  });
  thead.append(header);
  table.append(thead, tbody);
  fill();
  return table;
}

/** Render a finished query into a run card. */
export function renderResult(card, { columns, rows, truncated }) {
  const plan = analyse(columns, rows);
  card.rows.textContent = `${rows.length} ROW${rows.length === 1 ? '' : 'S'}${truncated ? ' · FIRST 100 SHOWN' : ''}`;
  card.chart.replaceChildren();
  card.table.replaceChildren();
  card.csv.hidden = !rows.length;
  card.csv.onclick = () => {
    const blob = new Blob([toCsv(columns, rows)], { type: 'text/csv;charset=utf-8' });
    const link = Object.assign(document.createElement('a'), { href: URL.createObjectURL(blob), download: 'ask-the-warehouse.csv' });
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  };

  if (plan.kind === 'empty') {
    card.table.append(el('p', 'empty', 'The query ran, but returned no rows.'));
    return plan;
  }
  if (plan.kind === 'stats') {
    card.chart.append(statTiles(columns, rows[0], plan));
  } else if (plan.kind === 'line' || plan.kind === 'bars') {
    const head = el('div', 'chart-head');
    const by = plan.numbered ? 'row' : plan.labels.map(i => humanize(columns[i]).toLowerCase()).join(' and ');
    const title = el('p', 'chart-title', `${humanize(columns[plan.measure])} by ${by}`);
    head.append(title);
    const facts = summary(columns, rows, plan);
    card.chart.append(head);
    if (facts) card.chart.append(facts);
    if (plan.kind === 'line') {
      const labels = rows.map((r, i) => labelFor(columns, r, plan.labels, i));
      card.chart.append(lineChart(labels, [{ name: humanize(columns[plan.measure]), values: rows.map(r => r[plan.measure]), tone: 'accent' }], { height: 190 }));
    } else {
      const shown = rows.slice(0, 12);
      card.chart.append(barChart(shown.map((r, i) => ({ label: labelFor(columns, r, plan.labels, i), value: r[plan.measure] })), { measure: humanize(columns[plan.measure]) }));
      if (plan.numbered) card.chart.append(el('p', 'chart-note', 'The SQL returned no label column, so rows are numbered in the order SQLite returned them.'));
      if (rows.length > shown.length) card.chart.append(el('p', 'chart-note', `Chart shows the first ${shown.length} of ${rows.length} rows; the table has them all.`));
    }
  }
  const wrap = el('div', 'table-scroll');
  wrap.append(sortableTable(columns, rows, plan));
  card.table.append(wrap);
  return plan;
}
