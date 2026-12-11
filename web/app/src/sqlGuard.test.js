import test from 'node:test';
import assert from 'node:assert/strict';
import { cleanSql, guardedQuery } from './sqlGuard.js';

test('accepts a single read-only query and caps its result', () => {
  assert.equal(guardedQuery('SELECT city FROM dim_customer;'),
    'SELECT * FROM (SELECT city FROM dim_customer\n) LIMIT 101');
});

test('allows a semicolon or blocked word inside a string', () => {
  assert.match(guardedQuery("SELECT 'DROP; TABLE' AS note"), /DROP; TABLE/);
});

test('rejects a second statement', () => {
  assert.throws(() => guardedQuery('SELECT 1; DROP TABLE dim_customer'), /one SQL statement/);
});

test('rejects a write in a common table expression', () => {
  assert.throws(() => guardedQuery('WITH x AS (DELETE FROM fact_sales RETURNING *) SELECT * FROM x'), /DELETE/);
});

test('rejects unclosed quotes and comments', () => {
  assert.throws(() => guardedQuery("SELECT 'oops"), /Unclosed/);
  assert.throws(() => guardedQuery('SELECT 1 /*'), /Unclosed/);
});

test('strips a markdown fence around model SQL', () => {
  assert.equal(cleanSql('```sql\nSELECT 1\n```'), 'SELECT 1');
  assert.equal(cleanSql('```\nSELECT 2;\n```\n'), 'SELECT 2;');
  assert.equal(cleanSql('  SELECT 3  '), 'SELECT 3');
});

import { readFileSync } from 'node:fs';
import { repairHint } from './repairHint.js';
const schema = readFileSync(new URL('../public/schema.sql', import.meta.url), 'utf8');

test('repair hint names the table and join for a misplaced column', () => {
  assert.equal(repairHint('no such column: year', schema),
    'The column year belongs to the table dim_date. Join it with: JOIN dim_date AS d ON d.date_id = s.date_id (where fact_sales AS s). Prefix columns with their table alias.');
  assert.match(repairHint('no such function: YEAR', schema), /dim_date\.year/);
  assert.match(repairHint('no such column: c.colour', schema), /no column named colour/);
});
