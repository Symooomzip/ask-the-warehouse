// A front-end safety check before SQL reaches an isolated, read-only SQLite DB.
// SQLite's PRAGMA query_only is the second line of defense in dbWorker.js.
const FORBIDDEN = new Set([
  'INSERT', 'UPDATE', 'DELETE', 'DROP', 'ALTER', 'CREATE', 'REPLACE',
  'PRAGMA', 'ATTACH', 'DETACH', 'VACUUM', 'ANALYZE', 'REINDEX',
  'BEGIN', 'COMMIT', 'ROLLBACK', 'SAVEPOINT', 'RELEASE', 'EXPLAIN',
  'LOAD_EXTENSION',
]);

// Small models often wrap SQL in a markdown fence. eval/score_predictions.py
// applies the same rule for its lenient score.
export function cleanSql(text) {
  const match = /^\s*```[A-Za-z]*\s*\n?([\s\S]*?)\n?```\s*$/.exec(text);
  return (match ? match[1] : text).trim();
}

export function guardedQuery(input) {
  if (typeof input !== 'string' || !input.trim() || input.length > 4096 || input.includes('\0')) {
    throw new Error('The model must return one short SQLite SELECT query.');
  }

  // Mask strings, quoted identifiers, and comments so semicolons and words
  // inside them cannot be mistaken for executable SQL tokens.
  let masked = '';
  for (let i = 0; i < input.length;) {
    const char = input[i];
    const next = input[i + 1];
    if (char === '-' && next === '-') {
      const end = input.indexOf('\n', i + 2);
      const count = (end === -1 ? input.length : end) - i;
      masked += ' '.repeat(count);
      i += count;
    } else if (char === '/' && next === '*') {
      const end = input.indexOf('*/', i + 2);
      if (end === -1) throw new Error('Unclosed SQL comment.');
      masked += ' '.repeat(end + 2 - i);
      i = end + 2;
    } else if (char === "'" || char === '"' || char === '`' || char === '[') {
      const close = char === '[' ? ']' : char;
      let end = i + 1;
      for (; end < input.length; end++) {
        if (input[end] === close) {
          if (input[end + 1] === close && char !== '[') { end++; continue; }
          break;
        }
      }
      if (end === input.length) throw new Error('Unclosed SQL quote.');
      masked += ' '.repeat(end + 1 - i);
      i = end + 1;
    } else {
      masked += char;
      i++;
    }
  }

  const semicolons = [...masked.matchAll(/;/g)].map(match => match.index);
  if (semicolons.length > 1 || (semicolons.length === 1 && masked.slice(semicolons[0] + 1).trim())) {
    throw new Error('Only one SQL statement is allowed.');
  }
  const keywords = [...masked.matchAll(/[A-Za-z_][A-Za-z0-9_]*/g)].map(match => match[0].toUpperCase());
  if (!['SELECT', 'WITH'].includes(keywords[0])) {
    throw new Error('Only a read-only SELECT query is allowed.');
  }
  for (const keyword of keywords) {
    if (FORBIDDEN.has(keyword)) throw new Error(`Blocked SQL keyword: ${keyword}`);
  }
  const statement = (semicolons.length ? input.slice(0, semicolons[0]) : input).trim();
  // A subquery preserves grouping and ORDER BY while bounding the result.
  return `SELECT * FROM (${statement}\n) LIMIT 101`;
}
