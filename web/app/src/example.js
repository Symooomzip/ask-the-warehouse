import './menu.js';

(() => {
  const all = selector => Array.from(document.querySelectorAll(selector));
  const byId = id => document.getElementById(id);
  const phrases = {
    en: { limit: 'top 5 → LIMIT 5', sum: 'total sales amount → SUM(s.amount) + ORDER BY', year: 'in 2024 → WHERE d.year = 2024' },
    fr: { limit: '5 premiers → LIMIT 5', sum: 'montant total des ventes → SUM(s.amount) + ORDER BY', year: 'en 2024 → WHERE d.year = 2024' }
  };
  let language = 'en';
  let selectedPhrase = 'limit';
  function highlightPhrase() {
    for (const button of all('.phrase[data-map]')) {
      const chosen = button.dataset.map === selectedPhrase && !button.closest('[hidden]');
      button.setAttribute('aria-pressed', String(chosen));
    }
    for (const clause of all('.sql-hit')) {
      clause.classList.toggle('active', clause.dataset.map === selectedPhrase);
    }
    byId('mapping').textContent = phrases[language][selectedPhrase];
  }
  for (const button of all('.phrase[data-map]')) {
    button.addEventListener('click', () => {
      selectedPhrase = button.dataset.map;
      highlightPhrase();
    });
  }
  for (const code of ['en', 'fr']) {
    byId(code).addEventListener('click', () => {
      language = code;
      for (const locale of ['en', 'fr']) {
        byId('question-' + locale).hidden = locale !== code;
        byId(locale).setAttribute('aria-pressed', String(locale === code));
      }
      highlightPhrase();
    });
  }
  highlightPhrase();

  // A single clock drives the parcel, the SQL reveal and the delivery of the example rows.
  // Positions and durations are choreography for the illustration.
  const duration = 6600;
  const stages = [
    { start: 0,    still: 0,     name: 'Question',  message: 'The question enters the sorting floor.' },
    { start: 0.24, still: 0.455, name: 'Translate', message: 'The label printer adds the example SQL.' },
    { start: 0.66, still: 0.72,  name: 'Check',     message: 'The scanner marks the example read-only check.' },
    { start: 0.82, still: 1,     name: 'Deliver',   message: 'The parcel is heading to the results tray.' }
  ];
  const lines = all('.code-line');
  const stations = all('.station');
  const stops = all('.stops button');
  const results = document.querySelector('.result-panel');
  const sorter = document.querySelector('.sorter');
  const replay = byId('replay');
  const motion = matchMedia('(prefers-reduced-motion: reduce)');
  let mode = 'ready';
  let offset = 0;
  let startedAt = null;
  let frameId = 0;
  let timeoutId = 0;
  let lastLineCount = -1;
  let lastStageKey = '';
  let lastPose = 0;
  let lastPaint = -Infinity;
  let visible = true;
  let paintParcel;

  sorter.addEventListener('conveyor-mounted', event => { paintParcel = event.detail; }, { once: true });
  function drawParcel(progress, now, force) {
    if (!visible || progress === lastPose || (!force && now - lastPaint < 1000 / 30)) return;
    // The page ships a still frame. Activate the embedded local library on first movement.
    const source = byId('conveyor-runtime');
    if (source) {
      const script = document.createElement('script');
      script.textContent = source.textContent;
      source.replaceWith(script);
    }
    if (paintParcel) paintParcel(progress);
    lastPose = progress;
    lastPaint = now;
  }

  function progressAt(now) {
    return startedAt === null ? offset : Math.min(1, offset + (now - startedAt) / duration);
  }
  function stageAt(progress) {
    return stages.findLastIndex(stage => progress >= stage.start);
  }
  function showLines(count) {
    if (count === lastLineCount) return;
    lastLineCount = count;
    lines.forEach((line, index) => line.classList.toggle('shown', index < count));
    byId('code-status').textContent = count === lines.length
      ? count + ' example lines · complete'
      : count + ' / ' + lines.length + ' example lines';
  }
  function sync(progress, now, force = false) {
    const index = stageAt(progress);
    const stage = stages[index];
    const haveResults = mode === 'ready' || mode === 'complete';
    const translate = Math.max(0, Math.min(1, (progress - stages[1].start) / 0.28));
    const count = haveResults || (motion.matches && index >= 1)
      ? lines.length : Math.ceil(translate * lines.length);
    showLines(count);
    const key = mode + '/' + index;
    if (lastStageKey !== key) {
      lastStageKey = key;
      stations.forEach((station, i) => station.classList.toggle('active', mode !== 'ready' && i === index));
      stops.forEach((stop, i) => stop.setAttribute('aria-pressed', String(i === index)));
      byId('phase').textContent = mode === 'playing' ? stage.name.toUpperCase() : mode.toUpperCase();
      const captions = {
        ready: 'Ready to play.',
        playing: stage.message,
        paused: 'Paused at ' + stage.name + '.',
        complete: 'Delivered. Five example rows are ready.'
      };
      byId('playback-text').textContent = captions[mode];
      replay.textContent = { ready: 'Play example →', playing: 'Pause example', paused: 'Resume example', complete: 'Replay example →' }[mode];
      results.toggleAttribute('data-waiting', !haveResults);
      results.setAttribute('aria-busy', String(!haveResults));
      stations[3].toggleAttribute('data-waiting', !haveResults);
      byId('row-count').textContent = haveResults ? '5' : '--';
      byId('delivery-state').textContent = haveResults ? '5 example rows' : 'Awaiting delivery';
      // The final still arrives exactly when the rows do, including reduced-motion playback.
    }
    const still = index === 3 && mode === 'playing' ? 0.84 : stage.still;
    drawParcel(motion.matches ? still : progress, now, force || key.endsWith('/3') && mode === 'complete');
  }
  function stopClock() {
    cancelAnimationFrame(frameId);
    clearTimeout(timeoutId);
    frameId = timeoutId = 0;
  }
  function tick() {
    if (mode !== 'playing' || document.hidden) return;
    const now = performance.now();
    const progress = progressAt(now);
    if (progress >= 1) {
      mode = 'complete';
      offset = 1;
      startedAt = null;
      stopClock();
      sync(1, now, true);
      return;
    }
    sync(progress, now);
    if (motion.matches) {
      const nextStop = stages[stageAt(progress) + 1]?.start ?? 1;
      timeoutId = setTimeout(tick, Math.max(1, (nextStop - progress) * duration + 1));
    } else if (visible) {
      frameId = requestAnimationFrame(tick);
    } else {
      // SQL playback continues when the visitor scrolls to the output.
      timeoutId = setTimeout(tick, 100);
    }
  }
  function rerender() {
    stopClock();
    if (mode === 'playing' && !document.hidden) tick();
    else sync(progressAt(performance.now()), performance.now(), true);
  }
  replay.addEventListener('click', () => {
    const now = performance.now();
    if (mode === 'playing') {
      offset = progressAt(now);
      startedAt = null;
      mode = offset >= 1 ? 'complete' : 'paused';
    } else {
      if (mode !== 'paused') offset = 0;
      mode = 'playing';
      startedAt = now;
    }
    rerender();
  });
  stops.forEach((button, index) => button.addEventListener('click', () => {
    offset = stages[index].still;
    startedAt = null;
    mode = offset === 1 ? 'complete' : 'paused';
    rerender();
  }));
  document.addEventListener('visibilitychange', () => {
    if (mode !== 'playing') return;
    const now = performance.now();
    if (document.hidden) {
      offset = progressAt(now);
      startedAt = null;
      stopClock();
    } else {
      startedAt = now;
      rerender();
    }
  });
  if ('IntersectionObserver' in window) {
    new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      rerender();
    }).observe(sorter);
  }
  motion.addEventListener('change', rerender);
  sync(0, performance.now());
})();

