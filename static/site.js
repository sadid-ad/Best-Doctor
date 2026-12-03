const menu = document.querySelector('.menu-toggle');
if (menu) {
  menu.addEventListener('click', () => {
    const nav = document.querySelector('#main-menu');
    if (nav) menu.setAttribute('aria-expanded', nav.classList.toggle('open'));
  });
}

const joinMenu = document.querySelector('#join-menu');
const joinBtn = document.querySelector('#join-btn');
if (joinMenu && joinBtn) {
  joinBtn.addEventListener('click', (e) => {
    e.preventDefault();
    const isOpen = joinMenu.classList.toggle('open');
    joinBtn.setAttribute('aria-expanded', isOpen);
  });
  document.addEventListener('click', (e) => {
    if (!joinMenu.contains(e.target)) {
      joinMenu.classList.remove('open');
      joinBtn.setAttribute('aria-expanded', 'false');
    }
  });
}

const params = new URLSearchParams(location.search);
document.querySelectorAll('form[method=get] select').forEach(el => {
  if (params.has(el.name)) el.value = params.get(el.name);
});

const toggle = document.querySelector('#view-mode');
if (toggle) {
  toggle.addEventListener('click', () => {
    const cards = document.querySelector('#cards');
    if (!cards) return;
    const list = cards.classList.toggle('list');
    toggle.textContent = list ? 'Grid view' : 'List view';
    toggle.setAttribute('aria-pressed', list);
  });
}

for (const [parent, child] of [['division', 'district'], ['district', 'upazila']]) {
  const source = document.querySelector('select[name=' + parent + ']');
  const target = document.querySelector('select[name=' + child + ']') || (child === 'upazila' && document.querySelector('select[name=location]'));
  if (!source || !target) continue;
  source.addEventListener('change', async () => {
    const value = source.value;
    target.replaceChildren(new Option('Select ' + child, ''));
    target.dispatchEvent(new Event('change'));
    if (!value) return;
    const response = await fetch('/locations/options/?' + parent + '=' + encodeURIComponent(value));
    if (!response.ok || source.value !== value) return;
    for (const item of await response.json()) target.add(new Option(item.name_bn || item.name, item.id));
  });
}

// Enhance the server-validated date/time control with the chamber's free slots.
for (const field of document.querySelectorAll('input[name="start"][type="datetime-local"]')) {
  const chamber = field.form.querySelector('select[name="chamber"]');
  if (!chamber) continue;
  const day = document.createElement('input');
  day.type = 'date';
  day.value = field.value.split('T')[0];
  day.setAttribute('aria-label', 'Appointment date in Bangladesh');
  const times = document.createElement('select');
  times.setAttribute('aria-label', 'Available appointment time');
  const feedback = document.createElement('p');
  feedback.setAttribute('role', 'status');
  field.after(day, times, feedback);
  field.type = 'hidden';
  day.required = times.required = true;
  let sequence = 0;
  async function refreshTimes() {
    const current = ++sequence;
    const saved = field.value;
    field.value = '';
    times.replaceChildren(new Option('Select time', ''));
    feedback.textContent = 'Choose a chamber and date to see available times.';
    if (!chamber.value || !day.value) return;
    try {
      const response = await fetch('/chambers/' + chamber.value + '/slots/?date=' + day.value);
      if (!response.ok) throw new Error();
      const data = await response.json();
      if (sequence !== current) return;
      for (const slot of data.slots) times.add(new Option(slot, slot));
      if (saved && saved.startsWith(day.value + 'T') && data.slots.includes(saved.slice(11,16))) {
        times.value = saved.slice(11,16);
        field.value = saved;
      }
      feedback.textContent = data.slots.length ? 'Times shown in Bangladesh local time.' : 'No available times on this date.';
    } catch {
      if (sequence !== current) return;
      field.type = 'datetime-local';
      day.remove(); times.remove();
      feedback.textContent = 'Enter a date and time. Availability will be checked when you submit.';
    }
  }
  chamber.addEventListener('change', refreshTimes);
  day.addEventListener('change', refreshTimes);
  times.addEventListener('change', () => { field.value = times.value ? day.value + 'T' + times.value : ''; });
  refreshTimes();
}

const accountToggle = document.querySelector('input[name=create_account]');
if (accountToggle) {
  const details = document.querySelector('#account-fields');
  function showAccountFields() {
    if (!details) return;
    details.hidden = details.disabled = !accountToggle.checked;
  }
  accountToggle.addEventListener('change', showAccountFields);
  showAccountFields();
}

const columns = document.querySelector('#column-count');
if (columns) {
  columns.addEventListener('change', () => {
    const cards = document.querySelector('#cards');
    if (cards) cards.style.setProperty('--columns', columns.value);
  });
}

// Live autocomplete for symptom & doctor search inputs
for (const input of document.querySelectorAll('.hero-search input[name="q"], .directory-query')) {
  const listId = 'bd-suggest-' + Math.random().toString(36).slice(2, 8);
  const datalist = document.createElement('datalist');
  datalist.id = listId;
  input.setAttribute('list', listId);
  input.after(datalist);
  let timer = null;
  input.addEventListener('input', () => {
    const q = input.value.trim();
    clearTimeout(timer);
    if (q.length < 2) {
      datalist.replaceChildren();
      return;
    }
    timer = setTimeout(async () => {
      try {
        const res = await fetch('/api/v1/search/suggest/?q=' + encodeURIComponent(q));
        if (!res.ok) return;
        const data = await res.json();
        const opts = [];
        for (const item of (data.suggestions || [])) {
          const opt = document.createElement('option');
          opt.value = item.label;
          opts.push(opt);
        }
        if (input.value.trim() === q) datalist.replaceChildren(...opts);
      } catch {}
    }, 180);
  });
}
