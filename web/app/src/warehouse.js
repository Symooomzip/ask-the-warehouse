// "Know the warehouse": a mini dashboard and a schema explorer, built from a
// profile the database worker computes in the browser. Every "Ask" button puts
// a ready question in the playground so visitors learn what they can ask.
import { barChart, formatNumber, legend, lineChart, monthLabel } from './charts.js';

const TABLE_INFO = {
  fact_sales: {
    kind: 'Fact',
    about: 'One row per sale. Holds the numbers; the IDs point to who bought, what and when.',
    columns: {
      sale_id: 'Unique sale number',
      customer_id: 'Who bought → dim_customer',
      product_id: 'What was bought → dim_product',
      date_id: 'When, as yyyymmdd → dim_date',
      quantity: 'Units in the sale',
      discount: 'Fraction off the price (0 to 0.3)',
      amount: 'Money paid: quantity × unit price × (1 − discount)',
    },
    questions: [
      'What was the total sales amount in 2025?',
      'What is the average discount by customer segment?',
      'Combien de ventes ont eu une remise supérieure à 10 % ?',
    ],
  },
  dim_customer: {
    kind: 'Dimension',
    about: 'Who buys: name, city, customer segment and signup date.',
    columns: {
      customer_id: 'Unique customer number',
      name: 'Customer name (invented)',
      city: 'Moroccan city',
      segment: 'Retail, SME or Corporate',
      signup_date: 'Date the customer joined (yyyy-mm-dd)',
    },
    questions: [
      'Which five cities had the highest sales amount in 2025?',
      'How many customers signed up each year?',
      'Quels clients Corporate ont le plus dépensé en 2024 ?',
    ],
  },
  dim_product: {
    kind: 'Dimension',
    about: 'What is sold: product name, category and list price.',
    columns: {
      product_id: 'Unique product number',
      name: 'Product name',
      category: 'Product family',
      unit_price: 'List price before discount',
    },
    questions: [
      'What was the total sales amount by product category in 2024?',
      'What are the five most expensive products?',
      'Quels sont les 3 produits les plus vendus en quantité ?',
    ],
  },
  dim_date: {
    kind: 'Dimension',
    about: 'One row per day from 2023 to 2025, with the calendar parts already worked out.',
    columns: {
      date_id: 'Day key, yyyymmdd (joins fact_sales.date_id)',
      date: 'The day (yyyy-mm-dd)',
      year: 'Calendar year',
      quarter: 'Quarter, 1 to 4',
      month: 'Month number, 1 to 12',
      month_name: 'Month name in English',
      day_of_week: 'Monday to Sunday',
      is_weekend: '1 on Saturday and Sunday, else 0',
    },
    questions: [
      'What was the total sales amount by month in 2024?',
      'Compare total sales amount on weekends and weekdays in 2025.',
      'Quel trimestre de 2025 a eu le plus de ventes ?',
    ],
  },
};
const ORDER = ['fact_sales', 'dim_customer', 'dim_product', 'dim_date'];

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

// IDs and keys read better without thousands separators (20230103, not 20,230,103).
function show(column, value) {
  if (value === null || value === undefined) return 'NULL';
  if (typeof value !== 'number' || /_id$|^is_|^year$/.test(column)) return String(value);
  return formatNumber(value);
}

function askButton(question, onAsk, label = 'Ask this') {
  const button = el('button', 'ask-chip', label);
  button.type = 'button';
  button.title = question;
  button.addEventListener('click', () => onAsk(question));
  return button;
}

// ---------- dashboard ----------

function change(current, previous) {
  if (!previous) return null;
  return (current - previous) / previous;
}

function kpiTile(label, value, delta, note) {
  const tile = el('div', 'kpi');
  tile.append(el('small', '', label), el('strong', '', value));
  const foot = el('div', 'kpi-foot');
  if (delta !== null && delta !== undefined) {
    const up = delta >= 0;
    const badge = el('span', `delta ${up ? 'up' : 'down'}`, `${up ? '▲' : '▼'} ${Math.abs(delta * 100).toFixed(1)}%`);
    badge.setAttribute('aria-label', `${up ? 'up' : 'down'} ${Math.abs(delta * 100).toFixed(1)} percent`);
    foot.append(badge);
  }
  foot.append(el('span', '', note));
  tile.append(foot);
  return tile;
}

function chartCard(title, subtitle, chart, question, onAsk, wide = false) {
  const card = el('figure', `dash-card${wide ? ' wide' : ''}`);
  const head = el('figcaption', 'dash-head');
  const text = el('div');
  text.append(el('h3', '', title), el('p', '', subtitle));
  head.append(text, askButton(question, onAsk));
  card.append(head, ...[chart].flat());
  return card;
}

function renderDashboard(host, data, onAsk) {
  const years = data.kpis.map(row => row[0]);
  const latest = data.kpis.at(-1);
  const prior = data.kpis.at(-2);
  const [year, revenue, orders, customers] = latest;
  const [, prevRevenue, prevOrders, prevCustomers] = prior || [];
  const kpis = el('div', 'kpis');
  kpis.append(
    kpiTile(`Revenue ${year}`, formatNumber(revenue, { compact: true, precision: 2 }), change(revenue, prevRevenue), `vs ${year - 1}`),
    kpiTile(`Orders ${year}`, formatNumber(orders), change(orders, prevOrders), `vs ${year - 1}`),
    kpiTile(`Active customers ${year}`, formatNumber(customers), change(customers, prevCustomers), `vs ${year - 1}`),
    kpiTile(`Average order ${year}`, formatNumber(revenue / orders, { decimals: 0 }),
      prior ? change(revenue / orders, prevRevenue / prevOrders) : null, `vs ${year - 1}`),
  );

  const monthOf = y => Array.from({ length: 12 }, (_, i) => data.monthly.find(r => r[0] === y && r[1] === i + 1)?.[2] ?? null);
  const months = Array.from({ length: 12 }, (_, i) => monthLabel(i + 1));
  const series = [
    { name: String(year - 1), values: monthOf(year - 1), tone: 'muted' },
    { name: String(year), values: monthOf(year), tone: 'accent' },
  ].filter(s => years.includes(Number(s.name)));
  const trend = [legend(series.map(s => ({ name: s.name, tone: s.tone }))), lineChart(months, series, { height: 210 })];

  const grid = el('div', 'dash-grid');
  grid.append(
    chartCard('Monthly revenue', `${year} against ${year - 1} · peaks in Nov–Dec`, trend,
      `What was the total sales amount by month in ${year}?`, onAsk, true),
    chartCard('Revenue by category', `${year}`, barChart(data.byCategory.map(([label, value]) => ({ label, value })), { measure: 'Revenue' }),
      `What was the total sales amount by product category in ${year}?`, onAsk),
    chartCard('Top cities', `${year} · revenue`, barChart(data.byCity.map(([label, value]) => ({ label, value })), { measure: 'Revenue' }),
      `Which five cities had the highest sales amount in ${year}?`, onAsk),
    chartCard('Customer segments', `${year} · revenue`, barChart(data.bySegment.map(([label, value]) => ({ label, value })), { measure: 'Revenue' }),
      `What was the total sales amount by customer segment in ${year}?`, onAsk),
  );
  host.replaceChildren(kpis, grid);
}

// ---------- schema explorer ----------

function columnRow(table, column) {
  const info = TABLE_INFO[table]?.columns[column.name] || '';
  const row = el('li', 'col-row');
  const name = el('code', 'col-name', column.name);
  const tags = el('span', 'col-tags');
  if (column.pk) tags.append(el('span', 'tag key', 'KEY'));
  if (/→/.test(info)) tags.append(el('span', 'tag link', 'LINK'));
  tags.append(el('span', 'tag', column.type));
  const head = el('div', 'col-head');
  head.append(name, tags);
  row.append(head, el('p', 'col-about', info));
  if (column.values) {
    const chips = el('div', 'values');
    column.values.forEach(value => chips.append(el('span', 'value', String(value))));
    row.append(chips);
  } else if (column.range && column.range[0] !== null) {
    const [lo, hi] = column.range;
    const text = column.distinct ? `${formatNumber(column.distinct)} values · ${lo} … ${hi}` : `${show(column.name, lo)} … ${show(column.name, hi)}`;
    row.append(el('p', 'col-range', text));
  }
  return row;
}

function sampleTable(table) {
  const wrap = el('div', 'sample-wrap');
  const grid = el('table', 'sample');
  const head = el('tr');
  table.columns.forEach((column, i) => {
    const th = el('th', typeof table.sample[0]?.[i] === 'number' ? 'num' : '', column.name);
    th.scope = 'col';
    head.append(th);
  });
  const thead = el('thead'); thead.append(head);
  const tbody = el('tbody');
  table.sample.forEach(values => {
    const tr = el('tr');
    values.forEach((value, i) => tr.append(el('td', typeof value === 'number' ? 'num' : '', show(table.columns[i].name, value))));
    tbody.append(tr);
  });
  grid.append(thead, tbody);
  wrap.append(grid);
  return wrap;
}

function tablePanel(table, onAsk) {
  const info = TABLE_INFO[table.name] || { kind: 'Table', about: '', questions: [] };
  const panel = el('div', 'table-panel');
  const intro = el('div', 'table-intro');
  const title = el('h3');
  title.append(el('code', '', table.name), el('span', `kind ${info.kind.toLowerCase()}`, info.kind));
  intro.append(title, el('p', '', info.about), el('p', 'table-count', `${formatNumber(table.count)} rows · ${table.columns.length} columns`));
  const ideas = el('div', 'ideas');
  ideas.append(el('span', 'ideas-label', 'Questions to try'));
  info.questions.forEach(question => ideas.append(askButton(question, onAsk, question)));
  intro.append(ideas);
  const columns = el('ul', 'col-list');
  table.columns.forEach(column => columns.append(columnRow(table.name, column)));
  const sample = el('div', 'sample-block');
  sample.append(el('h4', '', 'First 5 rows'), sampleTable(table));
  panel.append(intro, columns, sample);
  return panel;
}

function renderExplorer(host, data, onAsk) {
  const tables = ORDER.map(name => data.tables.find(t => t.name === name)).filter(Boolean);
  const tabs = el('div', 'table-tabs');
  tabs.setAttribute('role', 'tablist');
  tabs.setAttribute('aria-label', 'Warehouse tables');
  const panels = el('div', 'table-panels');
  const buttons = tables.map((table, i) => {
    const button = el('button', 'table-tab');
    button.type = 'button';
    button.id = `tab-${table.name}`;
    button.setAttribute('role', 'tab');
    button.setAttribute('aria-controls', `panel-${table.name}`);
    button.append(el('code', '', table.name), el('small', '', `${formatNumber(table.count)} rows`));
    const panel = tablePanel(table, onAsk);
    panel.id = `panel-${table.name}`;
    panel.setAttribute('role', 'tabpanel');
    panel.setAttribute('aria-labelledby', button.id);
    panels.append(panel);
    return { button, panel, i };
  });
  function select(index, focus = false) {
    buttons.forEach(({ button, panel, i }) => {
      const on = i === index;
      button.setAttribute('aria-selected', String(on));
      button.tabIndex = on ? 0 : -1;
      panel.hidden = !on;
      if (on && focus) button.focus();
    });
  }
  buttons.forEach(({ button, i }) => {
    button.addEventListener('click', () => select(i));
    button.addEventListener('keydown', event => {
      const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
      if (!step) return;
      event.preventDefault();
      select((i + step + buttons.length) % buttons.length, true);
    });
    tabs.append(button);
  });
  const map = el('p', 'join-map');
  map.innerHTML = '<code>fact_sales</code> joins <code>dim_customer</code>, <code>dim_product</code> and <code>dim_date</code> by their <code>_id</code> columns. Years and months live in <code>dim_date</code>.';
  host.replaceChildren(map, tabs, panels);
  select(0);
}

export function mountWarehouse(profile, { onAsk }) {
  renderDashboard(document.getElementById('dashboard'), profile, onAsk);
  renderExplorer(document.getElementById('explorer'), profile, onAsk);
  document.getElementById('know').removeAttribute('aria-busy');
}
