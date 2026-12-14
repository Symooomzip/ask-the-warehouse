import './menu.js';
import { cleanSql, guardedQuery } from './sqlGuard.js';
import { mountSortingFloor } from './scene.js';
import { repairHint, repairMessage } from './repairHint.js';
import { renderResult } from './results.js';
import { mountWarehouse } from './warehouse.js';

const SYSTEM = 'Translate the user\'s question into one read-only SQLite SELECT query. Use only the listed tables and columns. Return SQL only, without markdown or explanation.';
const hosted = Boolean(import.meta.env.VITE_MODEL_ENDPOINT);
const endpoint = (import.meta.env.VITE_MODEL_ENDPOINT || 'http://127.0.0.1:8080').replace(/\/$/, '');
const MODELS = {
  tuned: { label: 'Fine-tuned (LoRA)', short: 'FINE-TUNED', lora: 1, examples: false },
  base: { label: 'Base + 3 examples', short: 'BASE + EXAMPLES', lora: 0, examples: true },
};

const byId = id => document.getElementById(id);
const scene = mountSortingFloor(byId('sorter-picture'));
const steps = [...document.querySelectorAll('.station')];
let schema = '';
let examples = [];
let worker;
let workerReady;
let nextQueryId = 1;
let running = false;
let modelReady = false;

function setStep(name, state) {
  const index = ['model', 'guard', 'sqlite', 'deliver'].indexOf(name);
  const station = [1, 2, 2, 3][index];
  steps.forEach((step, i) => step.classList.toggle('active', i === station));
  document.querySelectorAll('[data-stop]').forEach((stop, i) => {
    stop.setAttribute('aria-pressed', String(i === station));
  });
  scene.setStage(name, state);
}

function openWorker() {
  worker = new Worker(new URL('./dbWorker.js', import.meta.url), { type: 'module' });
  workerReady = new Promise((resolve, reject) => {
    function onMessage(event) {
      if (event.data.type === 'ready') { worker.removeEventListener('message', onMessage); resolve(); }
      if (event.data.type === 'init-error') { worker.removeEventListener('message', onMessage); reject(new Error(event.data.error)); }
    }
    worker.addEventListener('message', onMessage);
    worker.addEventListener('error', reject, { once: true });
  });
  return workerReady;
}

async function executeSql(sql) {
  await workerReady;
  const id = nextQueryId++;
  const current = worker;
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      current.removeEventListener('message', onMessage);
      current.terminate();
      openWorker().catch(() => {});
      reject(new Error('SQLite query exceeded the 2-second browser limit.'));
    }, 2000);
    function onMessage(event) {
      if (event.data.id !== id) return;
      clearTimeout(timer);
      current.removeEventListener('message', onMessage);
      event.data.type === 'result' ? resolve(event.data) : reject(new Error(event.data.error));
    }
    current.addEventListener('message', onMessage);
    current.postMessage({ type: 'query', id, sql });
  });
}

// ---------- model connection, including a sleeping free-tier server ----------

function setConnection(state, label) {
  const badge = byId('connection');
  badge.className = `connection ${state}`;
  badge.textContent = label;
}

async function ping() {
  const response = await fetch(`${endpoint}/v1/models`, { signal: AbortSignal.timeout(8000), cache: 'no-store' });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
}

async function connect() {
  const where = hosted ? 'HOSTED' : 'LOCAL';
  setConnection('waiting', 'CONNECTING…');
  const started = Date.now();
  // A free Hugging Face Space sleeps when idle; the first request wakes it.
  while (Date.now() - started < 180000) {
    try {
      await ping();
      modelReady = true;
      setConnection('ready', `${where} MODEL READY`);
      byId('wake-note').hidden = true;
      return;
    } catch {
      if (!hosted) break;
      const seconds = Math.round((Date.now() - started) / 1000);
      setConnection('waiting', `WAKING MODEL SERVER · ${seconds}s`);
      byId('wake-note').hidden = false;
      await new Promise(resolve => setTimeout(resolve, 4000));
    }
  }
  setConnection('error', `${where} MODEL OFFLINE`);
  byId('wake-note').hidden = false;
  byId('wake-note').textContent = hosted ?
    'The model server did not answer. You can still play the recorded example.' :
    'Start the local llama.cpp server (see web/app/README.md), then reload.';
}

// ---------- one output card per model ----------

function makeCard(modelKey) {
  const card = byId('card-template').content.firstElementChild.cloneNode(true);
  const q = name => card.querySelector(`[data-part="${name}"]`);
  const parts = {
    root: card, model: modelKey, sql: q('sql'), badge: q('badge'), status: q('status'),
    attempt: q('attempt'), table: q('table'), chart: q('chart'), rows: q('rows'), copy: q('copy'), csv: q('csv'),
    timing: q('timing'), finalSql: '',
  };
  q('name').textContent = MODELS[modelKey].label;
  parts.copy.addEventListener('click', async () => {
    await navigator.clipboard.writeText(parts.finalSql);
    parts.copy.textContent = 'Copied';
    setTimeout(() => { parts.copy.textContent = 'Copy SQL'; }, 1500);
  });
  return parts;
}

function buildMessages(modelKey, question, userContent) {
  const shots = MODELS[modelKey].examples ? examples.flatMap(example => [
    { role: 'user', content: `Question: ${example.question}` },
    { role: 'assistant', content: example.sql },
  ]) : [];
  return [
    { role: 'system', content: SYSTEM },
    ...shots,
    { role: 'user', content: userContent || `Schema:\n${schema}\n\nQuestion: ${question}` },
  ];
}

async function streamSql(card, messages, onFirstToken) {
  const response = await fetch(`${endpoint}/v1/chat/completions`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      messages, temperature: 0, seed: 42, max_tokens: 192, stream: true,
      // The server keeps the adapter loaded; scale 0 is the untouched base model.
      lora: [{ id: 0, scale: MODELS[card.model].lora }],
    }),
    signal: AbortSignal.timeout(90000),
  });
  if (response.status === 429) throw new Error('The demo has reached its request limit for now. Please try again later.');
  if (!response.ok) throw new Error(`Model request failed: HTTP ${response.status}`);
  if (!response.body) throw new Error('The model returned no stream.');
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let sql = '';
  while (true) {
    const { done, value } = await reader.read();
    buffer += decoder.decode(value || new Uint8Array(), { stream: !done }).replace(/\r\n/g, '\n');
    const blocks = buffer.split('\n\n');
    buffer = blocks.pop();
    for (const block of blocks) {
      for (const line of block.split('\n')) {
        if (!line.startsWith('data:')) continue;
        const data = line.slice(5).trim();
        if (data === '[DONE]') continue;
        let chunk;
        try { chunk = JSON.parse(data); } catch { continue; }
        if (chunk.error) throw new Error(chunk.error.message || 'The model stream failed.');
        const piece = chunk.choices?.[0]?.delta?.content || '';
        if (piece) {
          if (!sql) onFirstToken?.();
          sql += piece;
          card.sql.textContent = sql;
          card.status.textContent = 'Model is streaming SQL…';
        }
      }
    }
    if (done) break;
  }
  if (!sql.trim()) throw new Error('The model returned no SQL.');
  return sql;
}

async function checkAndRun(sql) {
  guardedQuery(sql); // throws a readable error for blocked SQL
  return executeSql(sql);
}

async function runCard(card, question, { repair, primary }) {
  const startedAt = performance.now();
  const messages = buildMessages(card.model, question);
  card.badge.textContent = 'STREAMING';
  card.sql.classList.add('streaming');
  const firstToken = () => {
    const ms = Math.round(performance.now() - startedAt);
    card.timing.textContent = `first token ${ms} ms`;
    if (primary) byId('first-token').textContent = ms;
  };
  let raw = await streamSql(card, messages, firstToken);
  let sql = cleanSql(raw);
  card.sql.classList.remove('streaming');
  if (primary) setStep('guard', 'active');
  let attempts = 1;
  let result;
  try {
    card.status.textContent = 'Checking read-only structure…';
    result = await checkAndRun(sql);
  } catch (error) {
    if (!repair) throw error;
    // Self-correction: turn the SQLite error into a schema-aware hint and ask once more.
    // The broken SQL is not sent back: a 0.5B model tends to copy it unchanged.
    const message = error.message || String(error);
    attempts = 2;
    card.attempt.hidden = false;
    card.attempt.querySelector('code').textContent = sql;
    card.attempt.querySelector('[data-part="attempt-error"]').textContent = message;
    card.attempt.querySelector('[data-part="hint"]').textContent = repairHint(message, schema);
    card.badge.textContent = 'REPAIRING';
    card.status.textContent = 'First query was rejected. Retrying with a hint from the schema…';
    card.sql.textContent = '';
    card.sql.classList.add('streaming');
    if (primary) setStep('model', 'active');
    raw = await streamSql(card, buildMessages(card.model, question, repairMessage(schema, question, message)));
    sql = cleanSql(raw);
    card.sql.classList.remove('streaming');
    if (primary) setStep('guard', 'active');
    result = await checkAndRun(sql);
  }
  card.finalSql = sql;
  card.copy.disabled = false;
  if (primary) setStep('sqlite', 'active');
  renderResult(card, result);
  card.badge.textContent = attempts === 2 ? 'REPAIRED · EXECUTED' : 'READ-ONLY · EXECUTED';
  card.status.textContent = result.truncated ?
    'Query ran; first 100 rows shown. Check whether the SQL answers your question.' :
    'Query ran in your browser. Check whether the SQL answers your question.';
  return { attempts, rows: result.rows.length };
}

function selectedModels() {
  const mode = document.querySelector('input[name="model"]:checked')?.value || 'tuned';
  return mode === 'compare' ? ['base', 'tuned'] : [mode];
}

async function run() {
  if (running) return;
  const question = byId('question').value.trim();
  if (question.length < 5) { byId('question').focus(); return; }
  if (!modelReady) {
    byId('sql-status').textContent = 'The model server is not ready yet. Please wait for the badge to say READY.';
    return;
  }
  running = true;
  byId('run').disabled = true;
  byId('run-mode').textContent = 'PROCESSING';
  byId('first-token').textContent = '—';
  byId('attempts').textContent = '—';
  byId('row-count').textContent = '—';
  byId('sql-status').textContent = 'Waiting for the first SQL token…';
  const keys = selectedModels();
  const outputs = byId('outputs');
  outputs.classList.toggle('compare', keys.length > 1);
  const cards = keys.map(makeCard);
  outputs.replaceChildren(...cards.map(card => card.root));
  scene.reset();
  setStep('model', 'active');
  const repair = byId('repair').checked;
  try {
    if (!schema || !examples.length) throw new Error('The schema or prompt examples are not ready yet.');
    const results = await Promise.allSettled(cards.map((card, i) =>
      runCard(card, question, { repair, primary: i === 0 })));
    results.forEach((result, i) => {
      if (result.status === 'rejected') {
        cards[i].badge.textContent = 'RUN STOPPED';
        cards[i].sql.classList.remove('streaming');
        cards[i].status.textContent = result.reason?.message || String(result.reason);
        cards[i].rows.textContent = 'NO RESULT';
        cards[i].table.innerHTML = '<p class="empty">No rows: the query was rejected or failed.</p>';
      }
    });
    const join = values => values.join(' · ');
    byId('attempts').textContent = join(results.map(r => r.status === 'fulfilled' ? r.value.attempts : '✕'));
    byId('row-count').textContent = join(results.map(r => r.status === 'fulfilled' ? r.value.rows : '✕'));
    const ok = results.filter(r => r.status === 'fulfilled').length;
    if (ok === results.length) {
      setStep('deliver', 'done');
      byId('run-mode').textContent = 'COMPLETE';
      byId('sql-status').textContent = keys.length > 1 ?
        'Both models answered. Compare their SQL and rows below.' : 'Query ran in your browser. Results below.';
    } else {
      setStep(ok ? 'deliver' : 'guard', ok ? 'done' : 'failed');
      byId('run-mode').textContent = ok ? 'PARTIAL' : 'ERROR';
      byId('sql-status').textContent = results.find(r => r.status === 'rejected').reason?.message || 'The run stopped.';
    }
    if (window.matchMedia('(max-width:720px)').matches) byId('outputs').scrollIntoView({ behavior: 'smooth' });
  } catch (error) {
    setStep('model', 'failed');
    byId('run-mode').textContent = 'ERROR';
    byId('sql-status').textContent = error.message || String(error);
  } finally {
    running = false;
    byId('run').disabled = false;
  }
}

byId('run').addEventListener('click', run);
byId('question').addEventListener('keydown', event => {
  if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') run();
});
document.querySelectorAll('[data-question]').forEach(button => button.addEventListener('click', () => {
  byId('question').value = button.dataset.question;
  byId('question').focus();
}));

function askQuestion(question) {
  byId('question').value = question;
  byId('playground').scrollIntoView({ behavior: 'smooth', block: 'start' });
  byId('question').focus({ preventScroll: true });
  byId('sql-status').textContent = modelReady ? 'Question ready. Press Run question.' : 'Question ready. It can run once the model server is ready.';
}

async function loadProfile() {
  await workerReady;
  const id = nextQueryId++;
  const current = worker;
  const profile = await new Promise((resolve, reject) => {
    function onMessage(event) {
      if (event.data.id !== id) return;
      current.removeEventListener('message', onMessage);
      event.data.type === 'profile' ? resolve(event.data.profile) : reject(new Error(event.data.error));
    }
    current.addEventListener('message', onMessage);
    current.postMessage({ type: 'profile', id });
  });
  mountWarehouse(profile, { onAsk: askQuestion });
}

openWorker()
  .then(loadProfile)
  .catch(error => {
    byId('sql-status').textContent = `Warehouse could not load: ${error.message}`;
    byId('dashboard').replaceChildren(Object.assign(document.createElement('p'), { className: 'empty', textContent: `Warehouse could not load: ${error.message}` }));
  });
Promise.all([
  fetch(`${import.meta.env.BASE_URL}schema.sql`).then(response => response.text()),
  fetch(`${import.meta.env.BASE_URL}few_shot_examples.json`).then(response => response.json()),
]).then(([schemaText, promptExamples]) => { schema = schemaText; examples = promptExamples; })
  .catch(error => { byId('sql-status').textContent = `Prompt assets could not load: ${error.message}`; });
connect();
