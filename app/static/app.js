'use strict';
const $ = id => document.getElementById(id);
const COLORS = { vocals:'#f0b429', drums:'#ef7d57', bass:'#7fb069', guitar:'#5fa8d3', piano:'#c08bd6', other:'#8fa3ad' };
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
const clock = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;

let messageTimer;
function showMessage(text) {
  $('message').textContent = text;
  $('message').hidden = false;
  clearTimeout(messageTimer);
  messageTimer = setTimeout(() => $('message').hidden = true, 7000);
}
async function api(path, options) {
  const r = await fetch('/api/' + path, options);
  if (!r.ok) {
    const body = await r.json().catch(() => ({}));
    throw new Error(typeof body.detail === 'string' ? body.detail : `Request failed (${r.status})`);
  }
  return r;
}
const store = (key, value) => localStorage.setItem(key, JSON.stringify(value));
const stored = key => { try { return JSON.parse(localStorage.getItem(key)) || {}; } catch { return {}; } };
const guard = fn => async (...args) => { try { await fn(...args); } catch (e) { showMessage(e.message); } };

// A share of 0 or nothing shows the moving "working" animation instead of an empty bar.
function setBar(bar, share) { if (share) bar.value = share; else bar.removeAttribute('value'); }

/* ---------- splitting options ---------- */
const SETS = { 4: ['vocals', 'drums', 'bass'], 6: ['vocals', 'drums', 'bass', 'guitar', 'piano'], 2: ['vocals'] };
const Split = (() => {
  const saved = Object.assign({ set: '6', picks: SETS[6], quality: '', engine: 'roformer', overlap: 2, passes: 1 }, stored('split'));
  const radio = name => document.querySelector(`[name=${name}]:checked`)?.value;
  const boxes = [...document.querySelectorAll('#picks input')];
  let speed = {}, seconds = 240;
  function show() {
    $('picks').hidden = radio('set') !== 'custom';
    $('advanced').hidden = radio('quality') !== 'custom';
    const s = speed[radio('quality')], many = seconds === 240 ? 'a 4-minute song' : 'this song';
    $('estimate').textContent = s ? `About ${clock(s * seconds)} min for ${many} on this computer.` : '';
  }
  function choose(name, value) { const r = document.querySelector(`[name=${name}][value="${value}"]`); if (r) r.checked = true; }
  function read() {
    const set = radio('set'), picks = set === 'custom' ? boxes.filter(b => b.checked).map(b => b.value) : SETS[set];
    return { set, picks, quality: radio('quality'), engine: $('engine').value, overlap: +$('overlap').value, passes: +$('passes').value };
  }
  $('split').addEventListener('change', () => { store('split', read()); show(); });
  return {
    init(status) {
      speed = status.speed;
      if (!radio('set')) {
        choose('set', saved.set); choose('quality', saved.quality || status.recommended);
        boxes.forEach(b => b.checked = saved.picks.includes(b.value));
        $('engine').value = saved.engine; $('overlap').value = saved.overlap; $('passes').value = saved.passes;
      }
      show();
    },
    addTo(form) {
      const o = read();
      if (!o.picks.length) throw new Error('Choose at least one instrument.');
      form.append('stems', o.picks.join(',')); form.append('quality', o.quality);
      if (o.quality === 'custom') for (const k of ['engine', 'overlap', 'passes']) form.append(k, o[k]);
    },
    moveTo(place, length = 240) { $(place).append($('split')); seconds = length; show(); },
  };
})();
async function loadStatus() {
  const status = await (await api('status')).json();
  $('gpu').textContent = status.gpu ? `GPU: ${status.gpu}` : 'No GPU found. Splitting is disabled.';
  $('gpu').classList.toggle('bad', !status.gpu);
  Split.init(status);
}
let againJob = null;
function askAgain(j) {
  againJob = j;
  $('againSong').textContent = j.title;
  Split.moveTo('splitAgain', j.duration);
  $('again').showModal();
}
$('again').onclose = () => Split.moveTo('splitHome');
$('againCancel').onclick = () => $('again').close();
$('againGo').onclick = guard(async () => {
  const form = new FormData();
  try { Split.addTo(form); await api(`jobs/${againJob.id}/split`, { method: 'POST', body: form }); }
  finally { $('again').close(); }
  await refresh();
});

/* ---------- songs ---------- */
let pollTimer, watching = null;

const rows = new Map();        // song id -> its row, kept between refreshes so bars animate smoothly
function songRow(job) {
  const key = [job.status, job.title, job.error, job.bpm, job.split_at, job.notice].join('|');
  let row = rows.get(job.id);
  if (row?.key !== key) { row = buildRow(job); row.key = key; rows.set(job.id, row); }
  if (row.bar) {
    row.small.textContent = job.step + (job.progress ? ` ${Math.round(job.progress * 100)}%` : '');
    setBar(row.bar, job.progress);
    row.bar.hidden = job.status === 'queued';
  }
  return row.li;
}
function buildRow(job) {
  const li = document.createElement('li'), info = document.createElement('div'), note = document.createElement('div');
  let small, bar;
  info.className = 'info';
  info.append(job.title);
  if (job.status === 'error') { note.className = 'error'; note.textContent = job.error; }
  else {
    small = document.createElement('small');
    note.append(small);
    if (job.status === 'done')
      small.textContent = `${job.stems.length} stems, ${clock(job.duration)}, ${job.bpm ? Math.round(job.bpm) + ' BPM, ' : ''}split in ${Math.round(job.split_seconds)} s${job.split ? `, ${job.split.quality} quality` : ', older AI model'}`;
    else {
      bar = document.createElement('progress');
      bar.setAttribute('aria-label', `Progress of ${job.title}`);
      note.append(bar);
    }
  }
  info.append(note);
  if (job.notice) {
    const failed = document.createElement('div');
    failed.className = 'error'; failed.textContent = job.notice;
    info.append(failed);
  }
  li.append(info);
  if (job.status === 'done') {
    const open = document.createElement('button');
    open.textContent = 'Open mixer';
    open.onclick = guard(() => openJob(job));
    const again = document.createElement('button');
    again.textContent = 'Split again';
    again.onclick = () => askAgain(job);
    li.append(open, again);
  }
  if (job.status === 'error') {
    const again = document.createElement('button');
    again.textContent = 'Retry';
    again.onclick = guard(async () => {
      again.disabled = true;
      try { await api(`jobs/${job.id}/retry`, { method: 'POST' }); } finally { await refresh(); }
    });
    li.append(again);
  }
  if (job.status === 'done' || job.status === 'error') {
    const del = document.createElement('button');
    del.textContent = 'Delete';
    del.onclick = guard(async () => {
      if (!confirm(`Delete "${job.title}" and its stems?`)) return;
      await api('jobs/' + job.id, { method: 'DELETE' });
      await refresh();
    });
    li.append(del);
  }
  return { li, small, bar };
}

async function refresh() {
  clearTimeout(pollTimer);
  const jobs = await (await api('jobs')).json();
  for (const id of rows.keys()) if (!jobs.some(j => j.id === id)) rows.delete(id);
  const wanted = jobs.map(songRow), list = $('songs');
  if (wanted.length !== list.children.length || wanted.some((li, i) => li !== list.children[i])) list.replaceChildren(...wanted);
  const mine = jobs.find(j => j.id === watching);
  if (mine && mine.status === 'done') {
    watching = null;
    loadStatus().catch(() => {});                              // the time estimates have changed
    if (!$('home').hidden) openJob(mine).catch(e => showMessage(e.message));
  }
  if (jobs.some(j => j.status === 'queued' || j.status === 'working'))
    pollTimer = setTimeout(() => refresh().catch(() => pollTimer = setTimeout(refresh, 3000)), 700);
}

async function submit(path, field, value) {
  const form = new FormData();
  form.append(field, value);
  Split.addTo(form);
  $('sending').hidden = false; setBar($('sendingBar'), 0);
  try { watching = (await send(path, form, share => setBar($('sendingBar'), share))).id; }
  finally { $('sending').hidden = true; }
  await refresh();
}
function send(path, form, onProgress) {   // fetch cannot report upload progress
  return new Promise((done, fail) => {
    const x = new XMLHttpRequest();
    x.open('POST', '/api/' + path);
    x.responseType = 'json';
    x.upload.onprogress = e => onProgress(e.lengthComputable && e.loaded < e.total ? e.loaded / e.total : 0);
    x.onload = () => x.status < 300 ? done(x.response)
      : fail(new Error(typeof x.response?.detail === 'string' ? x.response.detail : `Request failed (${x.status})`));
    x.onerror = () => fail(new Error('Could not reach the app. Is it still running?'));
    x.send(form);
  });
}
const upload = guard(async file => { if (file) await submit('jobs', 'file', file); });
$('linkForm').onsubmit = guard(async e => {
  e.preventDefault();
  $('linkGo').disabled = true;
  try { await submit('links', 'url', $('link').value); $('link').value = ''; }
  finally { $('linkGo').disabled = false; }
});
$('file').onchange = e => { upload(e.target.files[0]); e.target.value = ''; };
// Accept drops anywhere, so a near miss does not make the browser navigate to the file.
addEventListener('dragover', e => { e.preventDefault(); $('drop').classList.add('over'); });
addEventListener('dragleave', e => { if (!e.relatedTarget) $('drop').classList.remove('over'); });
addEventListener('drop', e => {
  e.preventDefault();
  $('drop').classList.remove('over');
  if (!$('home').hidden) upload(e.dataTransfer.files[0]);
});

/* ---------- playback ---------- */
let ctx, master, job = null, lanes = [], duration = 0;
let playing = false, anchorPos = 0, anchorTime = 0, cents = 0, openToken = 0;
const rate = () => 2 ** (cents / 1200);
let paused = false;            // Pause key is down; with playing and wind both off this means "not stopped"
let wind = null;               // {dir, pos, start, source, gain} while rewinding or fast-forwarding
const WIND_SPEED = 10, WIND_RAMP = 0.5;
function windDistance(t) {     // song seconds covered t seconds after pressing the key
  if (t <= 0) return 0;
  const r = Math.min(t, WIND_RAMP);
  return r + (WIND_SPEED - 1) * r * r / (2 * WIND_RAMP) + Math.max(0, t - WIND_RAMP) * WIND_SPEED;
}
const position = (t = ctx.currentTime) =>
  clamp(wind ? wind.pos + wind.dir * windDistance(t - wind.start) : playing ? anchorPos + Math.max(0, t - anchorTime) * rate() : anchorPos, 0, duration);

function stopSources() {
  for (const l of lanes) if (l.source) { l.source.onended = null; l.source.stop(); l.source.disconnect(); l.source = null; }
}
function startSources(pos) {
  stopSources();
  const when = ctx.currentTime + 0.05;   // one shared start time keeps the stems in sync
  for (const l of lanes) {
    l.source = ctx.createBufferSource();
    l.source.buffer = l.buffer;
    l.source.playbackRate.value = rate();
    l.source.connect(l.gain);
    l.source.start(when, pos);
  }
  anchorPos = pos; anchorTime = when; playing = true; paused = false;
  lanes[0].source.onended = () => { stopSources(); playing = false; anchorPos = 0; draw(); };
}
function halt() {              // stop whatever is moving and keep the marker there
  anchorPos = position();
  playing = false;
  stopSources();
  if (wind) {
    wind.source.onended = null;
    wind.gain.gain.setTargetAtTime(0, ctx.currentTime, 0.02);
    wind.source.stop(ctx.currentTime + 0.1);
    wind = null;
  }
}
function pauseKey() {
  if (paused) return play();
  if (!playing && !wind) return;
  halt();
  paused = true;
  draw();
}
function stopKey() {
  if (playing || wind || paused) halt(); else anchorPos = 0;   // second press: back to the beginning
  paused = false;
  draw();
}
function tape(dir) {           // small mono copy of the current mix; reversed for rewind
  const step = 4, n = Math.floor(lanes[0].buffer.length / step);
  const out = ctx.createBuffer(1, n, ctx.sampleRate / step), o = out.getChannelData(0);
  for (const l of lanes) {
    if (!l.level) continue;
    const d = l.buffer.getChannelData(0);
    for (let i = 0; i < n; i++) o[i] += d[i * step] * l.level;
  }
  return dir < 0 ? (o.reverse(), out) : out;
}
async function windKey(dir) {
  if (wind && wind.dir === dir) return;
  const token = openToken;
  await ctx.resume();
  if (token !== openToken) return;
  halt();
  paused = false;
  const pos = anchorPos;
  if (dir < 0 ? pos <= 0 : pos >= duration) return draw();
  const source = ctx.createBufferSource(), gain = ctx.createGain(), start = ctx.currentTime + 0.03;
  source.buffer = tape(dir);
  source.playbackRate.setValueAtTime(1, start);
  source.playbackRate.linearRampToValueAtTime(WIND_SPEED, start + WIND_RAMP);
  gain.gain.value = 0.25;
  source.connect(gain).connect(master);
  source.start(start, dir < 0 ? duration - pos : pos);
  source.onended = () => { wind = null; anchorPos = dir < 0 ? 0 : duration; draw(); };
  wind = { dir, pos, start, source, gain };
  requestAnimationFrame(tick);
}
async function play() {
  if (playing) return;
  await ctx.resume();
  if (!lanes.length) return;
  halt();
  startSources(anchorPos >= duration - 0.05 ? 0 : anchorPos);
  requestAnimationFrame(tick);
}
function seek(pos) {
  pos = clamp(pos, 0, duration - 0.01);
  if (wind) halt();
  if (playing) startSources(pos); else anchorPos = pos;
  draw();
}
function setCents(value) {
  value = clamp(Number.isFinite(value) ? value : 0, -200, 200);
  if (playing) {
    const t = ctx.currentTime;
    if (t >= anchorTime) { anchorPos = position(t); anchorTime = t; }
    cents = value;
    for (const l of lanes) l.source.playbackRate.setValueAtTime(rate(), t);
  } else cents = value;
  $('cents').value = cents;
  $('centsNum').value = +cents.toFixed(1);
  describeSpeed();
  draw();
}
function describeSpeed() {
  const a = parseFloat($('tuning').value);
  const speed = `Speed ${(rate() * 100).toFixed(2)}%`;
  $('speedInfo').textContent = a > 0 ? `${speed}, now A = ${(a * rate()).toFixed(1)} Hz` : speed;
  $('to440').disabled = !(a > 0);
}
function draw() {
  const down = { play: playing, pause: paused, rewind: wind?.dir === -1, forward: wind?.dir === 1 };
  for (const id in down) $(id).setAttribute('aria-pressed', !!down[id]);
  const pos = position();
  $('time').textContent = `${clock(pos / rate())} / ${clock(duration / rate())}`;
  for (const l of lanes) l.head.style.left = `${pos / duration * 100}%`;
  drawMusic(pos);
  Lyrics.tick(pos);
}
function tick() { if (playing || wind) { draw(); requestAnimationFrame(tick); } }

/* ---------- chords and BPM ---------- */
const SHARPS = ['C','C#','D','D#','E','F','F#','G','G#','A','A#','B'], FLATS = ['C','Db','D','Eb','E','F','Gb','G','Ab','A','Bb','B'];
const PX = 70;                 // strip pixels per second of the song
let music = null, chordEls = [], shownChord = -1, shownShift = 0;
// Chords are named relative to the detected tuning, so this is the shift you actually hear.
const semitones = () => Math.round(12 * Math.log2((job.tuning || 440) * rate() / 440)) || 0;
const chordName = (c, shift) => c.root === null ? '–'
  : (music.flats ? FLATS : SHARPS)[(c.root + shift + 24) % 12] + c.quality;
function lastBefore(count, at, t) {   // index of the last item starting at or before t, or -1
  let lo = 0, hi = count;
  while (lo < hi) { const m = (lo + hi) >> 1; if (at(m) <= t) lo = m + 1; else hi = m; }
  return lo - 1;
}
async function loadMusic(j, token) {
  music = null; chordEls = []; shownChord = -1;
  $('music').hidden = false; $('musicBody').hidden = true; $('musicNote').hidden = false;
  $('musicNote').textContent = 'Detecting chords and BPM…';
  $('musicBar').hidden = false; setBar($('musicBar'), 0); $('chordOptions').hidden = true;
  let r;
  while ((r = await (await api(`jobs/${j.id}/analysis`)).json()).state === 'pending') {
    setBar($('musicBar'), r.progress);
    await new Promise(ok => setTimeout(ok, 1500));
    if (token !== openToken) return;
  }
  if (token !== openToken) return;
  $('musicBar').hidden = true;
  const used = j.chords || { detail: 'full', changes: 'normal', tempo: 'auto' };
  $('chDetail').value = used.detail; $('chChanges').value = used.changes; $('chTempo').value = used.tempo;
  $('chordOptions').hidden = false;
  if (r.state !== 'done') { $('musicNote').textContent = 'Chords and BPM could not be detected for this song.'; return; }
  music = r; shownShift = semitones();
  chordEls = r.chords.map(c => {
    const b = button(chordName(c, shownShift), 'Jump here', () => seek(c.start));
    b.removeAttribute('aria-label');
    b.style.left = c.start * PX + 'px'; b.style.width = (c.end - c.start) * PX + 'px';
    return b;
  });
  const ticks = r.beats.map(t => { const i = document.createElement('i'); i.style.left = t * PX + 'px'; return i; });
  $('stripInner').replaceChildren(...chordEls, ...ticks);
  $('musicNote').hidden = true; $('musicBody').hidden = false;
  draw();
}
$('chGo').onclick = guard(async () => {
  const form = new FormData(), chosen = { detail: $('chDetail').value, changes: $('chChanges').value, tempo: $('chTempo').value };
  for (const k in chosen) form.append(k, chosen[k]);
  await api(`jobs/${job.id}/analysis`, { method: 'POST', body: form });
  job.chords = chosen;
  await loadMusic(job, openToken);
});
function drawMusic(pos) {
  if (!music) return;
  const shift = semitones();
  if (shift !== shownShift) {
    shownShift = shift; shownChord = -1;
    chordEls.forEach((b, i) => b.textContent = chordName(music.chords[i], shift));
  }
  $('stripInner').style.transform = `translateX(${-pos * PX}px)`;
  const at = lastBefore(music.chords.length, i => music.chords[i].start, pos);
  if (at !== shownChord) {
    chordEls[shownChord]?.classList.remove('on');
    chordEls.forEach((b, i) => b.classList.toggle('on', i === at));
    shownChord = at;
    const next = music.chords[at + 1];
    $('chordNow').textContent = at < 0 ? '–' : chordName(music.chords[at], shift);
    $('chordNext').textContent = next ? `Next: ${chordName(next, shift)}` : '';
  }
  const beat = lastBefore(music.beats.length, i => music.beats[i], pos);
  $('beatDot').style.opacity = beat >= 0 && pos - music.beats[beat] < 0.12 ? 1 : 0.15;
  const text = music.bpm ? `${(music.bpm * rate()).toFixed(1)} BPM` : 'No steady beat';
  const now = music.bpm ? `now ${(music.tempo[Math.max(beat, 0)] * rate()).toFixed(1)}` : '';
  if ($('bpm').dataset.shown !== text + now) {
    const small = document.createElement('small');
    small.textContent = now;
    $('bpm').replaceChildren(text, small);
    $('bpm').dataset.shown = text + now;
  }
}

/* ---------- mixer ---------- */
function applyGains() {
  const solo = lanes.some(l => l.solo);
  for (const l of lanes) {
    l.level = (solo ? l.solo : !l.mute) ? l.volume : 0;
    l.gain.gain.setTargetAtTime(l.level, ctx.currentTime, 0.01);
    l.el.classList.toggle('silent', l.level === 0);
  }
}
function drawWave(l) {
  const c = l.canvas, w = c.width = c.clientWidth * devicePixelRatio, h = c.height = c.clientHeight * devicePixelRatio;
  if (!w) return;
  const g = c.getContext('2d'), data = l.buffer.getChannelData(0), step = data.length / w;
  g.fillStyle = COLORS[l.name];
  for (let x = 0; x < w; x++) {
    let peak = 0;
    const end = Math.min(data.length, (x + 1) * step), skip = Math.max(1, Math.floor(step / 60));
    for (let i = Math.floor(x * step); i < end; i += skip) peak = Math.max(peak, Math.abs(data[i]));
    const y = Math.max(1, Math.min(1, peak) * h);
    g.fillRect(x, (h - y) / 2, 1, y);
  }
}
function button(text, title, onclick) {
  const b = document.createElement('button');
  b.textContent = text; b.title = title; b.setAttribute('aria-label', title); b.onclick = onclick;
  return b;
}
function makeLane(name, buffer) {
  const l = { name, buffer, volume: 1, mute: false, solo: false, level: 1, gain: ctx.createGain() };
  l.gain.connect(master);
  l.el = document.createElement('div');
  l.el.className = 'lane';
  l.el.style.setProperty('--c', COLORS[name]);

  const left = document.createElement('div'), ctl = document.createElement('div'), label = document.createElement('span');
  ctl.className = 'ctl'; label.className = 'name'; label.textContent = name;
  const flag = (text, key) => {
    const b = button(text, `${key} ${name}`, () => { l[key] = !l[key]; b.setAttribute('aria-pressed', l[key]); applyGains(); });
    b.setAttribute('aria-pressed', false);
    return b;
  };
  ctl.append(label, flag('M', 'mute'), flag('S', 'solo'));
  const vol = document.createElement('input');
  Object.assign(vol, { type: 'range', min: 0, max: 1.5, step: 0.01, value: 1, title: 'Volume (double-click to reset)' });
  vol.setAttribute('aria-label', `${name} volume`);
  vol.oninput = () => { l.volume = +vol.value; applyGains(); };
  vol.ondblclick = () => { vol.value = 1; vol.oninput(); };
  left.append(ctl, vol);

  const wave = document.createElement('div');
  wave.className = 'wave';
  l.canvas = document.createElement('canvas');
  l.head = document.createElement('div');
  l.head.className = 'head';
  wave.append(l.canvas, l.head);
  wave.onclick = e => { const r = wave.getBoundingClientRect(); seek((e.clientX - r.left) / r.width * duration); };

  const dl = button('Download', `Download ${name}`, () => download(dl, { kind: 'stem', stem: name }));
  l.el.append(left, wave, dl);
  return l;
}

async function openJob(j) {
  const token = ++openToken;
  if (!ctx) {
    ctx = new AudioContext({ sampleRate: 44100 });
    master = ctx.createGain();
    master.connect(ctx.destination);
  }
  job = j;
  $('home').hidden = true; $('player').hidden = false; $('deck').hidden = true; $('loading').hidden = false;
  $('title').textContent = j.title;
  let buffers, ready = 0;
  const step = () => { if (token === openToken) setBar($('loadingBar'), ++ready / (2 * j.stems.length)); };
  setBar($('loadingBar'), 0);
  try {
    buffers = await Promise.all(j.stems.map(async s => {
      const data = await (await api(`jobs/${j.id}/stems/${s}?v=${j.split_at || 0}`)).arrayBuffer();
      step();
      const buffer = await ctx.decodeAudioData(data);
      step();
      return buffer;
    }));
  } catch (e) {
    if (token === openToken) closePlayer();
    throw e;
  }
  if (token !== openToken) return;   // the user went back while this was loading
  duration = buffers[0].duration;
  anchorPos = 0;
  lanes = j.stems.map((s, i) => makeLane(s, buffers[i]));
  $('lanes').replaceChildren(...lanes.map(l => l.el));
  $('loading').hidden = true; $('deck').hidden = false;
  $('tuning').value = j.tuning ?? '';
  $('tuningHint').textContent = j.tuning
    ? 'Tuning is estimated and measures only to the nearest semitone. If the song is a full key off, use the semitone buttons.'
    : 'No tuning could be detected. Type it in to use Play in 440.';
  lanes.forEach(drawWave);
  applyGains();
  setCents(0);
  Lyrics.open(j).catch(e => showMessage(e.message));
  loadMusic(j, token).catch(() => { $('musicBar').hidden = true; $('musicNote').textContent = 'Chords and BPM could not be loaded.'; });
}
function closePlayer() {
  openToken++;
  Lyrics.close();
  halt();
  paused = false;
  lanes.forEach(l => l.gain.disconnect());
  lanes = []; job = null; music = null;                // frees the decoded audio
  $('lanes').replaceChildren();
  $('player').hidden = true; $('home').hidden = false;
  refresh().catch(e => showMessage(e.message));
}

/* ---------- downloads ---------- */
const download = guard(async (btn, params) => {
  const token = Math.random().toString(36).slice(2), bar = document.createElement('progress');
  const q = new URLSearchParams({ ...params, token, fmt: $('fmt').value, cents: $('applySpeed').checked ? cents.toFixed(3) : 0 });
  const text = btn.textContent;
  btn.disabled = true; btn.replaceChildren('Preparing', bar);
  const timer = setInterval(async () => {
    try { setBar(bar, (await (await api('exports/' + token)).json()).progress); } catch { /* the export itself reports errors */ }
  }, 400);
  try {
    const r = await api(`jobs/${job.id}/export?${q}`);
    const cd = r.headers.get('content-disposition') || '';
    const encoded = cd.match(/filename\*=utf-8''([^;]+)/i), plain = cd.match(/filename="([^"]+)"/);
    const a = document.createElement('a');
    a.href = URL.createObjectURL(await r.blob());
    a.download = encoded ? decodeURIComponent(encoded[1]) : plain ? plain[1] : 'download';
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 60000);
  } finally { clearInterval(timer); btn.disabled = false; btn.textContent = text; }
});

/* ---------- controls ---------- */
$('play').onclick = guard(play);
$('pause').onclick = guard(async () => pauseKey());
$('stop').onclick = stopKey;
$('rewind').onclick = guard(() => windKey(-1));
$('forward').onclick = guard(() => windKey(1));
$('back').onclick = closePlayer;
$('master').oninput = e => master.gain.setTargetAtTime(+e.target.value, ctx.currentTime, 0.01);
$('cents').oninput = e => setCents(+e.target.value);
$('centsNum').onchange = e => setCents(parseFloat(e.target.value));
$('down').onclick = () => setCents(cents - 100);
$('up').onclick = () => setCents(cents + 100);
$('reset').onclick = () => setCents(0);
$('tuning').oninput = describeSpeed;
$('to440').onclick = guard(async () => {
  setCents(1200 * Math.log2(440 / parseFloat($('tuning').value)));
  await play();
});
$('dlMix').onclick = e => download(e.currentTarget, {
  kind: 'mix', gains: lanes.map(l => `${l.name}:${(l.level * $('master').value).toFixed(3)}`).join(','),
});
$('dlZip').onclick = e => download(e.currentTarget, { kind: 'zip' });
addEventListener('keydown', e => {
  if (e.code === 'Space' && lanes.length && !['INPUT', 'SELECT', 'BUTTON', 'TEXTAREA'].includes(e.target.tagName)) { e.preventDefault(); if (playing) pauseKey(); else play(); }
});
let resizeTimer;
addEventListener('resize', () => { clearTimeout(resizeTimer); resizeTimer = setTimeout(() => lanes.forEach(drawWave), 150); });

guard(async () => {
  await loadStatus();
  await refresh();
})();
