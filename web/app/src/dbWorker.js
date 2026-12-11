import initSqlJs from 'sql.js';
import wasmUrl from 'sql.js/dist/sql-wasm.wasm?url';
import { guardedQuery } from './sqlGuard.js';

let db;
async function initialize() {
  try {
    const SQL = await initSqlJs({ locateFile: () => wasmUrl });
    const response = await fetch(`${import.meta.env.BASE_URL}warehouse.db`);
    if (!response.ok) throw new Error(`Warehouse download failed: HTTP ${response.status}`);
    db = new SQL.Database(new Uint8Array(await response.arrayBuffer()));
    db.run('PRAGMA query_only = ON');
    self.postMessage({ type: 'ready' });
  } catch (error) {
    self.postMessage({ type: 'init-error', error: String(error.message || error) });
  }
}
initialize();

// Fixed queries written here, never model output: they feed the schema explorer
// and the dashboard. The database is read-only either way.
function all(sql) {
  const statement = db.prepare(sql);
  const rows = [];
  while (statement.step()) rows.push(statement.get());
  statement.free();
  return rows;
}

function profile() {
  const tables = all("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name").map(([name]) => {
    const columns = all(`PRAGMA table_info(${name})`).map(([, column, type, , , pk]) => ({ name: column, type, pk: Boolean(pk) }));
    const count = all(`SELECT COUNT(*) FROM ${name}`)[0][0];
    const statement = db.prepare(`SELECT * FROM ${name} LIMIT 5`);
    const sample = [];
    while (statement.step()) sample.push(statement.get());
    statement.free();
    for (const column of columns) {
      if (column.type === 'TEXT') {
        const distinct = all(`SELECT COUNT(DISTINCT ${column.name}) FROM ${name}`)[0][0];
        column.distinct = distinct;
        if (distinct <= 14) column.values = all(`SELECT ${column.name} FROM ${name} GROUP BY 1 ORDER BY COUNT(*) DESC, 1`).map(r => r[0]);
        else column.range = all(`SELECT MIN(${column.name}), MAX(${column.name}) FROM ${name}`)[0];
      } else if (!column.pk) {
        column.range = all(`SELECT MIN(${column.name}), MAX(${column.name}) FROM ${name}`)[0];
      }
    }
    return { name, count, columns, sample };
  });
  const kpis = all(`SELECT d.year, ROUND(SUM(f.amount), 2), COUNT(*), COUNT(DISTINCT f.customer_id)
                    FROM fact_sales f JOIN dim_date d ON d.date_id = f.date_id GROUP BY d.year ORDER BY d.year`);
  const monthly = all(`SELECT d.year, d.month, ROUND(SUM(f.amount), 2)
                       FROM fact_sales f JOIN dim_date d ON d.date_id = f.date_id GROUP BY 1, 2 ORDER BY 1, 2`);
  const byCategory = all(`SELECT p.category, ROUND(SUM(f.amount), 2) FROM fact_sales f
                          JOIN dim_product p ON p.product_id = f.product_id
                          JOIN dim_date d ON d.date_id = f.date_id WHERE d.year = 2025 GROUP BY 1 ORDER BY 2 DESC`);
  const byCity = all(`SELECT c.city, ROUND(SUM(f.amount), 2) FROM fact_sales f
                      JOIN dim_customer c ON c.customer_id = f.customer_id
                      JOIN dim_date d ON d.date_id = f.date_id WHERE d.year = 2025 GROUP BY 1 ORDER BY 2 DESC LIMIT 6`);
  const bySegment = all(`SELECT c.segment, ROUND(SUM(f.amount), 2), COUNT(*) FROM fact_sales f
                         JOIN dim_customer c ON c.customer_id = f.customer_id
                         JOIN dim_date d ON d.date_id = f.date_id WHERE d.year = 2025 GROUP BY 1 ORDER BY 2 DESC`);
  return { tables, kpis, monthly, byCategory, byCity, bySegment };
}

self.onmessage = event => {
  if (event.data?.type === 'profile' && db) {
    try { self.postMessage({ type: 'profile', id: event.data.id, profile: profile() }); }
    catch (error) { self.postMessage({ type: 'query-error', id: event.data.id, error: String(error.message || error) }); }
    return;
  }
  if (event.data?.type !== 'query' || !db) return;
  const { id, sql } = event.data;
  let statement;
  try {
    statement = db.prepare(guardedQuery(sql));
    const columns = statement.getColumnNames();
    const rows = [];
    while (statement.step() && rows.length < 101) rows.push(statement.get());
    self.postMessage({ type: 'result', id, columns, rows: rows.slice(0, 100),
                       truncated: rows.length > 100 });
  } catch (error) {
    self.postMessage({ type: 'query-error', id, error: String(error.message || error) });
  } finally {
    statement?.free();
  }
};
