import test from 'node:test';
import assert from 'node:assert/strict';
import { analyse, humanize } from './results.js';

test('a single row of numbers becomes headline tiles', () => {
  assert.equal(analyse(['total_sales'], [[7050000.5]]).kind, 'stats');
});

test('year and month labels become a line chart', () => {
  const rows = [[2024, 1, 10], [2024, 2, 12], [2024, 3, 9]];
  const plan = analyse(['year', 'month', 'total'], rows);
  assert.equal(plan.kind, 'line');
  assert.equal(plan.measure, 2);
});

test('a text label and a number become bars', () => {
  const plan = analyse(['city', 'sales'], [['Rabat', 3], ['Fes', 2]]);
  assert.deepEqual([plan.kind, plan.measure, plan.labels], ['bars', 1, [0]]);
});

test('numbers without a label are numbered, IDs are never measures', () => {
  assert.equal(analyse(['total'], [[1], [2]]).numbered, true);
  assert.equal(analyse(['customer_id', 'name'], [[1, 'A'], [2, 'B']]).kind, 'table');
});

test('humanize tidies SQL column names', () => {
  assert.equal(humanize('total_sales'), 'Total sales');
  assert.equal(humanize('SUM(amount)'), 'SUM amount');
});
