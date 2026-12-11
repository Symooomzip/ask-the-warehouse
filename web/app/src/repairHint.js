// Mirrors eval/repair_hint.py so the demo's retry matches the measured one.
const FUNCTION_HINTS = {
  YEAR: "SQLite has no YEAR() function. Use the dim_date.year column (join dim_date) or strftime('%Y', date).",
  MONTH: "SQLite has no MONTH() function. Use the dim_date.month column (join dim_date) or strftime('%m', date).",
  DAY: "SQLite has no DAY() function. Use strftime('%d', date).",
  QUARTER: 'SQLite has no QUARTER() function. Use the dim_date.quarter column (join dim_date).',
  DATE_FORMAT: 'SQLite has no DATE_FORMAT(). Use strftime().',
  EXTRACT: 'SQLite has no EXTRACT(). Use the dim_date columns or strftime().',
  CONCAT: 'SQLite has no CONCAT(). Use the || operator.',
  NOW: "SQLite has no NOW(). Use date('now').",
  DATEDIFF: 'SQLite has no DATEDIFF(). Use julianday(a) - julianday(b).',
};
const ALIASES = { dim_customer: 'c', dim_product: 'p', dim_date: 'd' };

export function parseSchema(schema) {
  const tables = {};
  const text = schema.replace(/--[^\n]*/g, '');
  for (const [, name, body] of text.matchAll(/CREATE TABLE\s+(\w+)\s*\(([\s\S]*?)\);/gi)) {
    tables[name] = body.split(',')
      .map(line => /^\s*(\w+)\s+\w+/.exec(line)?.[1])
      .filter(column => column && !['PRIMARY', 'FOREIGN', 'UNIQUE', 'CHECK', 'CONSTRAINT'].includes(column.toUpperCase()));
  }
  return tables;
}

function joinPath(table, tables) {
  if (table === 'fact_sales' || !tables.fact_sales) return '';
  const key = tables[table].find(column => column.endsWith('_id') && tables.fact_sales.includes(column));
  if (!key) return '';
  const alias = ALIASES[table] || table[0];
  return ` Join it with: JOIN ${table} AS ${alias} ON ${alias}.${key} = s.${key} (where fact_sales AS s).`;
}

export function repairHint(error, schema) {
  const tables = parseSchema(schema);
  const column = /no such column:\s*([\w.]+)/.exec(error);
  if (column) {
    const name = column[1].split('.').pop();
    const owner = Object.keys(tables).find(table => tables[table].some(c => c.toLowerCase() === name.toLowerCase()));
    if (owner) return `The column ${name} belongs to the table ${owner}.${joinPath(owner, tables)} Prefix columns with their table alias.`;
    const listing = Object.entries(tables).map(([table, columns]) => `${table}(${columns.join(', ')})`).join('; ');
    return `There is no column named ${name}. Use only these columns: ${listing}.`;
  }
  const fn = /no such function:\s*(\w+)/.exec(error);
  if (fn) return FUNCTION_HINTS[fn[1].toUpperCase()] || `SQLite has no ${fn[1]}() function. Use a built-in SQLite function.`;
  if (/no such table/.test(error)) return `Use only these tables: ${Object.keys(tables).join(', ')}.`;
  if (/ambiguous column/.test(error)) return 'Prefix every column with its table alias, for example s.amount or c.city.';
  if (/more than 100 rows|first 100/.test(error)) return 'Aggregate with GROUP BY or add LIMIT so the result has at most 100 rows.';
  return 'Write one valid SQLite SELECT query.';
}

export function repairMessage(schema, question, error) {
  return `Schema:\n${schema}\n\nQuestion: ${question}\n\nA previous attempt failed in SQLite: ${error}\nHint: ${repairHint(error, schema)}`;
}
