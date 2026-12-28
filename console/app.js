'use strict';

const $ = id => document.getElementById(id);
const historyRows = [];
let rows = [];
let busy = false;
let audioUrl;
const make = (tag, text, cls) => {
  const item = document.createElement(tag);
  if (text !== undefined) item.textContent = text;
  if (cls) item.className = cls;
  return item;
};

async function call(route, body = {}) {
  const binary = body instanceof ArrayBuffer;
  const response = await fetch('/api/' + route, {
    method: 'POST', headers: {'X-Local-Console': '1', 'Content-Type': binary ? 'audio/wav' : 'application/json'},
    body: binary ? body : JSON.stringify(body), redirect: 'error'
  });
  if (!response.ok) {
    const result = await response.json();
    throw new Error(result.error || 'Request failed. Check the local service.');
  }
  return route === 'speak' ? response.blob() : response.json();
}

function error(message) {
  $('error').textContent = message;
  $('error').hidden = !message;
}

async function run(button, message, action) {
  error('');
  const nodes = [...button.childNodes];
  button.disabled = true;
  button.textContent = message;
  try { await action(); }
  catch (cause) { error(cause.message); }
  finally {
    button.replaceChildren(...nodes);
    button.disabled = false;
  }
}

function page(id) {
  error('');
  document.querySelectorAll('.page').forEach(el => el.hidden = el.id !== id);
  document.querySelectorAll('nav button').forEach(el => {
    el.classList.toggle('selected', el.dataset.page === id);
    if (el.dataset.page === id) {
      $('breadcrumb').textContent = el.textContent;
      el.setAttribute('aria-current', 'page');
    } else el.removeAttribute('aria-current');
  });
  if (id !== 'query') $('player').pause();
  if (id === 'generate') $('labTitle').textContent = $('title').value || 'Select document';
  if (id === 'runtime') refresh();
  window.scrollTo(0, 0);
}

document.querySelectorAll('nav button').forEach(b => b.onclick = () => page(b.dataset.page));
$('connection').onclick = () => page('runtime');
$('currentSource').onclick = () => page('documents');
$('refresh').onclick = () => run($('refresh'), 'Checking…', refresh);

async function refresh() {
  let state;
  try { state = await call('status'); } catch { state = {}; }
  const names = ['api', 'model', 'speech'];
  names.forEach(key => $(key).className = state[key] ? 'up' : 'down');
  const connected = names.filter(k => state[k]).length;
  $('connection').querySelector('i').className = connected === 3 ? 'up' : 'down';
  $('connection').querySelector('span').textContent = connected + '/3 services online';
  $('timestamp').textContent = 'Last checked at ' + new Date().toLocaleTimeString();
  $('stats').replaceChildren();
  for (const [label, key] of [['Successful queries', 'requests'], ['Model tokens', 'tokens'], ['Index queue', 'queue']]) {
    const tile = make('div', label);
    tile.append(make('strong', state[key]?.toLocaleString() ?? '—'));
    $('stats').append(tile);
  }
  $('checks').replaceChildren();
  for (const [name, key] of [['API process', 'live'], ['PostgreSQL and Redis readiness', 'api'],
    [state.modelName || 'Local question model', 'model'], ['Speech adapter', 'speech']]) {
    const row = make('div', undefined, 'row');
    const status = make('span', state[key] ? 'Ready' : 'Unavailable');
    status.prepend(make('i', undefined, state[key] ? 'up' : 'down'));
    row.append(make('span', name), status);
    $('checks').append(row);
  }
}

function clearAudio() {
  $('player').pause();
  $('player').hidden = true;
  if (audioUrl) URL.revokeObjectURL(audioUrl);
}

function show(record) {
  clearAudio();
  $('answer').textContent = record.answer;
  $('mode').textContent = ({extractive:'Direct extract', model:'Model response', abstain:'No match'}[record.mode] || record.mode)
    + ' · ' + record.elapsed.toLocaleString() + ' ms';
  $('sources').replaceChildren();
  $('count').textContent = record.sources.length;
  record.sources.forEach((source, i) => {
    const box = make('article', undefined, 'source');
    const head = make('div', undefined, 'row');
    head.append($('currentSource').querySelector('svg').cloneNode(true),
      make('strong', source.title), make('span', 'Passage ' + source.passage, 'mono'));
    box.append(head, make('p', source.text));
    $('sources').append(box);
  });
  $('answerArea').hidden = false;
}

function remember(record) {
  historyRows.unshift(record);
  if (historyRows.length > 8) historyRows.pop();
  $('recent').replaceChildren();
  for (const item of historyRows) {
    const button = make('button', item.question);
    button.title = item.question;
    button.onclick = () => {
      if (busy) return;
      page('query');
      $('question').value = item.question;
      show(item);
    };
    $('recent').append(button);
  }
}

async function ask() {
  const question = $('question').value.trim();
  if (busy || question.length < 3) return;
  busy = true;
  $('voice').disabled = true;
  $('answerArea').hidden = true;
  $('question').readOnly = true;
  clearAudio();
  await run($('submit'), 'Searching…', async () => {
    const record = await call('ask', {question});
    record.question = question;
    show(record);
    remember(record);
    refresh();
  });
  $('question').readOnly = false;
  busy = false;
  $('voice').disabled = false;
}
$('questionForm').onsubmit = e => { e.preventDefault(); ask(); };
$('question').onkeydown = e => {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    $('questionForm').requestSubmit();
  }
};

$('copy').onclick = () => run($('copy'), 'Copied', async () => {
  await navigator.clipboard.writeText($('answer').textContent);
  await new Promise(resolve => setTimeout(resolve, 1000));
});
$('speak').onclick = () => run($('speak'), 'Synthesizing…', async () => {
  clearAudio();
  const text = $('answer').textContent;
  const blob = await call('speak', {text: text.replace(/\s+/g, ' ').slice(0, 500)});
  if (text !== $('answer').textContent) return;
  audioUrl = URL.createObjectURL(blob);
  $('player').src = audioUrl;
  $('player').hidden = false;
  if (text.length > 500) error('Playing only the first 500 characters.');
  try { await $('player').play(); } catch { /* manual playback remains available */ }
});

async function normalize(file) {
  if (file.size > 10000000) throw new Error('Choose an audio clip under 10 MB.');
  const audio = await new OfflineAudioContext(1, 1, 16000).decodeAudioData(await file.arrayBuffer());
  if (audio.duration > 30) throw new Error('Choose a clip up to 30 seconds.');
  const ctx = new OfflineAudioContext(1, audio.length, 16000);
  const src = ctx.createBufferSource();
  src.buffer = audio;
  src.connect(ctx.destination);
  src.start();
  const samples = (await ctx.startRendering()).getChannelData(0);
  const size = samples.length * 2;
  const wav = new DataView(new ArrayBuffer(size + 44));
  const label = (pos, text) => [...text].forEach((c, i) => wav.setUint8(pos + i, c.charCodeAt(0)));
  const uint = (pos, value) => wav.setUint32(pos, value, true);
  label(0, 'RIFF'); uint(4, size + 36); label(8, 'WAVEfmt '); uint(16, 16);
  // Mono PCM, 16 kHz, two bytes per sample.
  const word = (pos, value) => wav.setUint16(pos, value, true);
  word(20, 1); word(22, 1); uint(24, 16000); uint(28, 32000); word(32, 2); word(34, 16);
  label(36, 'data'); uint(40, size);
  samples.forEach((x, i) => wav.setInt16(44 + i * 2, Math.max(-1, Math.min(1, x)) * 32767, true));
  return wav.buffer;
}
$('voice').onclick = () => $('audioFile').click();
$('audioFile').onchange = () => run($('voice'), 'Transcribing…', async () => {
  const file = $('audioFile').files[0];
  $('audioFile').value = '';
  if (!file) return;
  if (busy) return;
  let result;
  try {
    busy = true;
    $('submit').disabled = true;
    $('question').readOnly = true;
    result = await call('transcribe', await normalize(file));
  } finally {
    $('submit').disabled = false;
    $('question').readOnly = false;
    busy = false;
  }
  $('question').value = result.text;
  clearAudio();
  $('answerArea').hidden = true;
  $('question').focus();
});

function documentInput() {
  return {title: $('title').value.trim(), text: $('source').value};
}
function resetLab() {
  rows = [];
  $('export').disabled = true;
  $('labStatus').textContent = '';
  $('candidates').replaceChildren();
  $('docStatus').textContent = '';
}
function setDocument(title, text) {
  resetLab();
  $('title').value = title;
  $('source').value = text;
  $('labTitle').textContent = title;
}
async function runbook() {
  const doc = await call('runbook');
  setDocument(doc.title, doc.text);
}
$('restore').onclick = () => run($('restore'), 'Opening…', runbook);
$('openFile').onclick = () => $('file').click();
$('file').onchange = () => run($('openFile'), 'Opening…', async () => {
  const file = $('file').files[0];
  $('file').value = '';
  if (!file) return;
  if (file.size > 240000) throw new Error('Use a smaller text file.');
  const text = new TextDecoder('utf-8', {fatal:true}).decode(await file.arrayBuffer());
  if (text.length > 60000) throw new Error('Limit documents to 60,000 characters.');
  setDocument(file.name.slice(0,120), text);
});
$('documentForm').oninput = resetLab;
$('documentForm').onsubmit = e => {
  e.preventDefault();
  run($('index'), 'Indexing…', async () => {
    const data = documentInput();
    const result = await call('index', data);
    if (data.text === $('source').value) {
      $('docStatus').textContent = result.ready ? result.title + ' is ready to query.' : 'Still indexing. Check again later.';
    }
    refresh();
  });
};
$('startLab').onclick = () => run($('startLab'), 'Generating…', async () => {
  resetLab();
  const data = documentInput();
  $('labStatus').textContent = 'Reading lines with the local model. This can take a minute.';
  const result = await call('generate', data).catch(cause => { resetLab(); throw cause; });
  if (data.text !== $('source').value || data.title !== $('title').value.trim()) return;
  rows = result.rows;
  $('labStatus').textContent = rows.length ? rows.length + ' candidates to review' : 'No questions passed grounding checks. Try simpler, self-contained lines.';
  for (const row of rows) {
    const box = make('article', undefined, 'candidate');
    const foot = make('div', undefined, 'row');
    const label = make('label', 'Approve');
    const input = make('input');
    input.type = 'checkbox';
    input.onchange = () => {
      row.review = input.checked ? 'approved' : 'pending';
      $('export').disabled = !rows.some(r => r.review === 'approved');
    };
    label.prepend(input);
    const use = make('button', 'Try question', 'pill');
    use.onclick = () => {
      if (!busy) {
        $('question').value = row.question;
        $('answerArea').hidden = true;
        page('query');
        $('question').focus();
      }
    };
    foot.append(label, use);
    box.append(make('p', row.source + ' · ' + row.model, 'mono'), make('h2', row.question), make('p', row.answer), foot);
    $('candidates').append(box);
  }
});
$('export').onclick = () => {
  const approved = rows.filter(r => r.review === 'approved');
  if (!approved.length) return;
  const file = new Blob([approved.map(row => JSON.stringify(row)).join('\n') + '\n'], {type:'application/x-ndjson'});
  const link = make('a');
  link.href = URL.createObjectURL(file);
  link.download = 'reviewed-questions.jsonl';
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 3000);
};

page('query');
refresh();
setInterval(() => { if (!document.hidden) refresh(); }, 20000);
runbook().catch(() => error('Runbook unavailable. Add a document to get started.'));
ask();
