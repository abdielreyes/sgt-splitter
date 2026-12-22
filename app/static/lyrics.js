'use strict';
/* Lyrics and notes panel. Loaded after app.js and uses its helpers and playback state. */
const Lyrics = (() => {
  let song = null, text = { notes: '', lyrics: '' }, lines = [], timed = false, current = -1;
  let saveTimer, dirty = false, pollTimer, holdUntil = 0, lastPos = 0, scrollAt = 0, ready = null;
  const prefs = Object.assign({ size: 22, speed: 1, side: true }, JSON.parse(localStorage.getItem('lyrics') || '{}'));
  const remember = () => localStorage.setItem('lyrics', JSON.stringify(prefs));

  /* ---------- text and saving ---------- */
  function parse(raw) {
    const out = [];
    let repeats = false;
    for (const row of raw.split(/\r?\n/)) {
      if (/^\[[a-z]+:.*\]\s*$/i.test(row)) continue;            // LRC metadata such as [ar:Artist]
      const m = row.match(/^\s*((?:\[\d+:\d+(?:[.:]\d+)?\]\s*)+)(.*)$/);
      if (!m) { out.push({ t: null, text: row }); continue; }
      const times = [...m[1].matchAll(/\[(\d+):(\d+(?:[.:]\d+)?)\]/g)].map(x => x[1] * 60 + parseFloat(x[2].replace(':', '.')));
      if (times.length > 1) repeats = true;
      for (const t of times) out.push({ t, text: m[2] });
    }
    return repeats ? out.filter(l => l.t !== null).sort((a, b) => a.t - b.t) : out;
  }
  function render() {
    lines = parse(text.lyrics);
    timed = lines.some(l => l.t !== null);
    current = -1;
    $('lyView').replaceChildren(...lines.map(l => {
      const p = document.createElement('p');
      p.textContent = l.text || '\u00a0';
      if (l.t !== null) { p.className = 'timed'; p.title = clock(l.t); p.onclick = () => { holdUntil = 0; seek(l.t); }; }
      l.el = p;
      return p;
    }));
    $('lyMode').querySelector('[value=follow]').disabled = !timed;
    $('lyMode').value = timed ? 'follow' : 'steady';
    showMode();
  }
  function setLyrics(value) {
    text.lyrics = value;
    $('lyEdit').value = value;
    render();
    changed();
  }
  function changed() {
    dirty = true;
    $('saved').textContent = 'Saving…';
    clearTimeout(saveTimer);
    saveTimer = setTimeout(save, 600);
  }
  async function save() {
    clearTimeout(saveTimer);
    if (!dirty || !song) return;
    dirty = false;
    const id = song.id;
    try {
      const body = JSON.stringify(text);
      await api(`jobs/${id}/text`, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' }, body,
        keepalive: body.length < 20000,                          // lets it finish if the page is closing
      });
      if (song?.id === id && !dirty) $('saved').textContent = 'Saved';
    } catch (e) {
      if (song?.id === id) { dirty = true; $('saved').textContent = 'Not saved'; saveTimer = setTimeout(save, 5000); }
      showMessage(`Your text was not saved: ${e.message}`);
    }
  }

  /* ---------- view ---------- */
  function editing(on) {
    $('lyEdit').hidden = !on; $('lyView').hidden = on;
    $('lyEditBtn').textContent = on ? 'Done' : 'Edit';
    if (!on) render();
  }
  function tab(name) {
    $('paneLyrics').hidden = name !== 'lyrics'; $('paneNotes').hidden = name !== 'notes';
    $('tabLyrics').setAttribute('aria-pressed', name === 'lyrics');
    $('tabNotes').setAttribute('aria-pressed', name === 'notes');
  }
  function showMode() { $('lySpeedBox').hidden = $('lyMode').value !== 'steady'; scrollAt = $('lyView').scrollTop; }
  function showPrefs() {
    $('lyView').style.fontSize = prefs.size + 'px';
    $('lySize').value = prefs.size; $('lySpeed').value = prefs.speed;
    $('lySpeedOut').textContent = `${prefs.speed.toFixed(2)}x`;
    $('deck').classList.toggle('alone', !prefs.side);
    document.body.classList.toggle('wide', !!song && prefs.side);
    $('sideToggle').textContent = prefs.side ? 'Hide lyrics' : 'Show lyrics';
  }
  function tick(pos) {
    const moving = playing || !!wind;
    $('fsPlay').textContent = playing ? 'Pause' : 'Play';
    const view = $('lyView'), delta = pos - lastPos;
    lastPos = pos;
    if (!song || view.hidden || !view.clientHeight) return;
    if (timed) {
      let at = -1;
      for (let i = 0; i < lines.length && !(lines[i].t > pos + 0.1); i++) if (lines[i].t !== null) at = i;
      if (at !== current) {
        lines[current]?.el.classList.remove('on');
        lines[at]?.el.classList.add('on');
        current = at;
        if ($('lyMode').value === 'follow' && performance.now() > holdUntil) {
          const el = lines[at]?.el;
          view.scrollTo({ top: el ? el.offsetTop - (view.clientHeight - el.offsetHeight) / 2 : 0, behavior: wind ? 'auto' : 'smooth' });
        }
      }
    }
    if ($('lyMode').value !== 'steady' || !delta) return;
    if (performance.now() < holdUntil) { scrollAt = view.scrollTop; return; }
    const perSecond = (view.scrollHeight - view.clientHeight) / duration * prefs.speed;
    // Small steps continue from wherever the reader is; jumps go to the matching place.
    scrollAt = moving && !wind && delta > 0 && delta < 1 ? scrollAt + delta * perSecond : pos * perSecond;
    scrollAt = clamp(scrollAt, 0, view.scrollHeight - view.clientHeight);
    view.scrollTop = scrollAt;
  }

  /* ---------- AI and online ---------- */
  async function poll() {
    clearTimeout(pollTimer);
    const id = song?.id;
    if (!id) return;
    const s = await (await api(`jobs/${id}/lyrics`)).json();
    if (song?.id !== id) return;
    const running = s.state === 'queued' || s.state === 'working';
    $('lyAi').disabled = running;
    $('lyBar').hidden = s.state !== 'working'; setBar($('lyBar'), s.progress);
    $('lyState').textContent = running ? `${s.step || 'Starting'}${s.progress ? ` ${Math.round(s.progress * 100)}%` : ''}` : s.state === 'error' ? s.error : '';
    $('lyState').className = s.state === 'error' ? 'error' : '';
    if (running) pollTimer = setTimeout(() => poll().catch(() => pollTimer = setTimeout(poll, 3000)), 1000);
    if (s.state !== 'done') return;
    if (!text.lyrics.trim()) { ready = s.text; await useReady(); return; }
    ready = s.text;
    $('lyReadyText').textContent = 'The transcription is ready. Using it replaces the current lyrics.';
    $('lyReady').hidden = false;
  }
  async function dismiss() {
    ready = null;
    $('lyReady').hidden = true;
    await api(`jobs/${song.id}/lyrics`, { method: 'DELETE' });
  }
  async function useReady() {
    setLyrics(ready);
    editing(false);
    await save();                                                // stored before the server forgets its copy
    if (!dirty) await dismiss();
  }
  async function search() {
    const id = song.id, list = $('lyResults');
    const wait = document.createElement('progress');
    wait.setAttribute('aria-label', 'Searching');
    list.replaceChildren(wait);
    let found;
    try { found = await (await api(`jobs/${id}/lyrics/search?q=${encodeURIComponent($('lyQuery').value)}`)).json(); }
    catch (e) { list.replaceChildren(); throw e; }
    if (song?.id !== id) return;
    if (!found.length) { list.replaceChildren('Nothing found. Try only the artist and title.'); return; }
    list.replaceChildren(...found.map(r => {
      const li = document.createElement('li'), info = document.createElement('div'), small = document.createElement('small');
      small.textContent = `${r.artist}, ${clock(r.duration)}, ${r.timed ? 'with times' : 'no times'}`;
      info.append(r.title, document.createElement('br'), small);
      const b = document.createElement('button');
      b.textContent = 'Use';
      b.onclick = () => {
        if (text.lyrics.trim() && !confirm('Replace the current lyrics?')) return;
        setLyrics(r.text); editing(false); list.replaceChildren();
        if (r.timed && Math.abs(r.duration - duration) > 3) showMessage('This version has a different length, so the times may not match.');
      };
      li.append(info, b);
      return li;
    }));
  }

  /* ---------- open and close ---------- */
  async function open(j) {
    song = j; dirty = false; ready = null; holdUntil = 0; lastPos = 0;
    text = { notes: '', lyrics: '' };
    $('side').inert = true;                                      // no typing until the saved text is here
    $('lyReady').hidden = true; $('lyResults').replaceChildren(); $('lyBar').hidden = true; $('saved').textContent = ''; $('lyState').textContent = '';
    $('lyQuery').value = j.title;
    tab('lyrics');
    const loaded = await (await api(`jobs/${j.id}/text`)).json();
    if (song !== j) return;
    text = loaded;
    $('notes').value = text.notes; $('lyEdit').value = text.lyrics;
    $('side').inert = false;
    showPrefs();
    editing(!text.lyrics.trim());
    $('lyView').scrollTop = 0;
    await poll();
  }
  function close() {
    clearTimeout(pollTimer);
    save();
    if (document.fullscreenElement) document.exitFullscreen();
    song = null; lines = []; current = -1;
    document.body.classList.remove('wide');
  }

  $('lyQuality').value = stored('lyricsQuality').quality || 'balanced';
  $('lyEdit').oninput = e => { text.lyrics = e.target.value; changed(); };
  $('notes').oninput = e => { text.notes = e.target.value; changed(); };
  $('lyEditBtn').onclick = () => editing($('lyEdit').hidden);
  $('tabLyrics').onclick = () => tab('lyrics');
  $('tabNotes').onclick = () => tab('notes');
  $('lySize').oninput = e => { prefs.size = +e.target.value; remember(); showPrefs(); };
  $('lySpeed').oninput = e => { prefs.speed = +e.target.value; remember(); showPrefs(); };
  $('lyMode').onchange = () => { showMode(); current = -1; holdUntil = 0; };
  $('sideToggle').onclick = () => { prefs.side = !prefs.side; remember(); showPrefs(); dispatchEvent(new Event('resize')); };
  for (const type of ['wheel', 'touchmove', 'pointerdown'])
    $('lyView').addEventListener(type, () => holdUntil = performance.now() + 4000, { passive: true });
  $('full').onclick = () => {
    const done = document.fullscreenElement ? document.exitFullscreen() : $('side').requestFullscreen();
    done.catch(() => showMessage('This browser did not allow fullscreen.'));
  };
  document.addEventListener('fullscreenchange', () => {
    const on = document.fullscreenElement === $('side');
    $('full').textContent = on ? 'Exit fullscreen' : 'Fullscreen';
    current = -1;
  });
  addEventListener('pagehide', save);
  $('fsPlay').onclick = guard(async () => playing ? pauseKey() : play());
  $('fsStop').onclick = stopKey;
  $('lyAi').onclick = guard(async () => {
    const form = new FormData();
    form.append('language', $('lyLang').value);
    form.append('quality', $('lyQuality').value);
    store('lyricsQuality', { quality: $('lyQuality').value });
    await api(`jobs/${song.id}/lyrics`, { method: 'POST', body: form });
    await poll();
  });
  $('lyUse').onclick = guard(useReady);
  $('lyDiscard').onclick = guard(dismiss);
  $('lySearch').onsubmit = e => { e.preventDefault(); guard(search)(); };
  return { open, close, tick };
})();
