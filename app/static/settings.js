'use strict';
/* Settings dialog: updates and storage. Loaded after app.js and uses its helpers. */
(() => {
  const bytes = n => n >= 1e9 ? `${(n / 1e9).toFixed(1)} GB` : `${Math.max(1, Math.round(n / 1e6))} MB`;
  const chosen = () => [...document.querySelectorAll('#storage input:checked')];

  async function showVersion() {
    const s = await (await api('settings')).json();
    $('version').textContent = s.version ? `Version ${s.version.replace(/^v/, '')}` : 'Running from source. Update with git pull and the setup script.';
    $('autoBox').hidden = !s.version;                              // only the downloaded app updates itself
    $('autoUpdate').checked = s.auto_update;
  }
  function count() {
    const total = chosen().reduce((sum, box) => sum + +box.dataset.bytes, 0);
    $('clean').disabled = !total;
    $('clean').textContent = total ? `Free up ${bytes(total)}` : 'Free up space';
  }
  async function showStorage() {
    const s = await (await api('storage')).json();
    $('space').textContent = `Your songs use ${bytes(s.songs)} and are never deleted here. Free on this disk: ${bytes(s.free)}.`;
    $('storage').replaceChildren(...s.items.map(item => {
      const li = document.createElement('li'), label = document.createElement('label'), box = document.createElement('input');
      const text = document.createElement('span'), small = document.createElement('small'), size = document.createElement('span');
      Object.assign(box, { type: 'checkbox', value: item.id, checked: item.safe });
      box.dataset.bytes = item.bytes;
      small.textContent = item.note;
      text.append(item.name, document.createElement('br'), small);
      size.textContent = bytes(item.bytes);
      label.append(box, text, size);
      li.append(label);
      return li;
    }));
    if (!s.items.length) $('storage').textContent = 'There is nothing to clean.';
    count();
  }
  const fail = (where, work) => async () => { try { await work(); } catch (e) { $(where).textContent = e.message; } };

  $('storage').addEventListener('change', count);
  $('settingsOpen').onclick = () => {
    $('updateState').textContent = $('cleanState').textContent = '';
    $('settings').showModal();
    fail('updateState', showVersion)();
    fail('cleanState', showStorage)();
  };
  $('settingsClose').onclick = () => $('settings').close();
  $('autoUpdate').onchange = fail('updateState', async () => {
    await api('settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ auto_update: $('autoUpdate').checked }) });
  });
  $('updateCheck').onclick = fail('updateState', async () => {
    $('updateState').textContent = 'Checking…';
    const u = await (await api('update')).json(), version = u.latest.replace(/^v/, '');
    if ($('autoBox').hidden) $('updateState').textContent = `The latest version is ${version}.`;
    else if (!u.newer) $('updateState').textContent = 'You have the latest version.';
    else {
      const a = document.createElement('a');
      Object.assign(a, { href: u.url, target: '_blank', rel: 'noopener', textContent: 'download it' });
      $('updateState').replaceChildren(`Version ${version} is available. `,
        ...($('autoUpdate').checked ? ['Close the app and open it again to install it.'] : ['Turn on automatic updates or ', a, '.']));
    }
  });
  $('clean').onclick = fail('cleanState', async () => {
    $('clean').disabled = true;
    try {
      const r = await (await api('storage/clean', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ items: chosen().map(b => b.value) }),
      })).json();
      $('cleanState').textContent = `${bytes(r.freed)} freed.`;
    } finally { await showStorage(); }
  });
})();
