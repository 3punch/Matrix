const $ = (id) => document.getElementById(id);
let latest = null;
let selectedMemoryAgent = 'aria';
let selectedEventType = 'guest_lecture';
let lastConnection = null;

const colors = {
  classroom: '#1d4ed8', library: '#eab308', office: '#a855f7', cafeteria: '#22c55e',
  yard: '#06b6d4', dorm: '#f43f5e', corridor: '#64748b', wall: '#334155',
};
const needLabels = { energy: 'انرژی', hunger: 'گرسنگی', focus: 'تمرکز', social: 'اجتماع' };

function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, (char) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
}

function toast(message) {
  const node = $('toast');
  node.textContent = message;
  node.classList.add('visible');
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => node.classList.remove('visible'), 2600);
}

function setConnection(online) {
  if (lastConnection === online) return;
  lastConnection = online;
  const node = $('connection');
  node.classList.toggle('online', online);
  node.innerHTML = `<span></span><b>${online ? 'متصل به شبیه‌سازی' : 'قطع ارتباط'}</b>`;
}

function renderClock(state) {
  $('clock-time').textContent = state.clock.time;
  $('clock-meta').textContent = `Day ${state.clock.day} · Tick ${state.clock.tick}`;
  const chip = $('status-chip');
  chip.classList.toggle('running', state.running);
  chip.innerHTML = `<span></span><b>${state.running ? 'در حال اجرا' : 'متوقف'}</b>`;
  $('play').innerHTML = state.running ? '<span>⏸</span> توقف' : '<span>▶</span> شروع';
  $('talk').disabled = state.agents.length < 2;
}

function renderMap(state) {
  const map = $('map');
  const positions = new Map();
  state.agents.forEach((agent) => {
    const key = `${agent.position.x},${agent.position.y}`;
    if (!positions.has(key)) positions.set(key, []);
    positions.get(key).push(agent);
  });
  const labels = new Map();
  state.world.locations.forEach((location) => {
    if (location.kind === 'corridor') return;
    const [left, top, right] = location.bounds;
    labels.set(`${Math.floor((left + right) / 2)},${top + 1}`, location.label);
  });
  const fragment = document.createDocumentFragment();
  state.world.tiles.forEach((tile) => {
    const node = document.createElement('div');
    node.className = `tile ${tile.kind}${tile.door ? ' door' : ''}`;
    node.title = `${tile.x}, ${tile.y} • ${tile.location || tile.kind}`;
    const key = `${tile.x},${tile.y}`;
    const occupants = positions.get(key) || [];
    if (occupants.length) {
      const marker = document.createElement('span');
      marker.className = `agent-marker ${occupants.length > 1 ? 'shared' : occupants[0].id}`;
      marker.textContent = occupants.length > 1 ? '*' : occupants[0].marker;
      marker.title = occupants.map((agent) => agent.name).join('، ');
      node.appendChild(marker);
    } else if (labels.has(key)) {
      const label = document.createElement('span');
      label.className = 'room-label';
      label.textContent = labels.get(key);
      node.appendChild(label);
    }
    fragment.appendChild(node);
  });
  map.replaceChildren(fragment);
  $('legend').innerHTML = state.world.locations.filter((item) => item.kind !== 'corridor').map((item) =>
    `<span><i style="background:${colors[item.kind] || '#64748b'}"></i>${esc(item.name)}</span>`).join('');
}

function actionText(agent, state) {
  if (agent.conversation_partner) {
    const target = state.agents.find((item) => item.id === agent.conversation_partner);
    return `talk_to ← ${target ? target.display_name : agent.conversation_partner}`;
  }
  const action = agent.active_action;
  if (action && action.kind === 'talk_to' && action.agent) {
    const target = state.agents.find((item) => item.id === action.agent);
    return `talk_to → ${target ? target.display_name : action.agent}`;
  }
  if (action && action.kind === 'move_to' && action.target) return `move_to → ${action.target}`;
  return agent.current_action || 'idle';
}

function renderAgents(state) {
  $('agent-count').textContent = `${state.agents.length} ACTIVE`;
  $('agents').innerHTML = state.agents.map((agent) => `
    <article class="agent-card">
      <div class="agent-head">
        <div class="avatar ${esc(agent.id)}">${esc(agent.marker)}</div>
        <div><h4>${esc(agent.name)} / ${esc(agent.display_name)}</h4><p>${esc(agent.role)}</p></div>
        <div class="agent-meta">${esc(actionText(agent, state))}<br>${esc(agent.location?.label || 'outside')} (${agent.position.x}, ${agent.position.y})</div>
      </div>
      <div class="needs">${Object.entries(agent.needs).map(([key, value]) => `
        <div class="need"><div class="need-label"><span>${needLabels[key]}</span><b>${value}/100</b></div><div class="need-track"><div class="need-fill ${key}" style="width:${value}%"></div></div></div>`).join('')}</div>
      <div class="agent-goal">هدف: ${esc(agent.goal)} • Planner: ${esc(agent.planner)}</div>
    </article>`).join('');
}

function renderDialogues(state) {
  if (!state.dialogues.length) {
    $('dialogues').innerHTML = '<div class="empty">هنوز گفت‌وگویی ثبت نشده است. «نمایش یادآوری» را بزنید.</div>';
    return;
  }
  const names = new Map(state.agents.map((agent) => [agent.id, agent.name]));
  $('dialogues').innerHTML = state.dialogues.slice().reverse().map((item) => `
    <article class="dialogue">
      <div class="dialogue-top"><span>${esc(item.topic)}</span>${item.memory_ids.length ? `<span class="memory-ref">memory ${item.memory_ids.map((id) => `#${id}`).join(' ')}</span>` : '<span>گفت‌وگوی جدید</span>'}</div>
      <p><b>${esc(names.get(item.speaker) || item.speaker)}:</b> ${esc(item.speaker_line)}</p>
      <p><b>${esc(names.get(item.listener) || item.listener)}:</b> ${esc(item.listener_line)}</p>
    </article>`).join('');
}

function renderMemories(state) {
  const select = $('memory-agent');
  if (select.options.length !== state.agents.length) {
    select.innerHTML = state.agents.map((agent) => `<option value="${esc(agent.id)}">${esc(agent.name)}</option>`).join('');
  }
  if (!state.agents.some((agent) => agent.id === selectedMemoryAgent)) selectedMemoryAgent = state.agents[0].id;
  select.value = selectedMemoryAgent;
  const records = state.memories[selectedMemoryAgent] || [];
  if (!records.length) {
    $('memories').innerHTML = '<div class="empty">حافظه پس از اولین تیک یا گفتگو ظاهر می‌شود.</div>';
    return;
  }
  $('memories').innerHTML = records.map((record) => `
    <article class="memory ${esc(record.kind)}"><div class="memory-head"><span>#${record.id} · ${esc(record.kind)}</span><span>D${record.day} ${esc(record.time)} · ${record.importance}/10</span></div><p>${esc(record.content)}</p></article>`).join('');
}

function renderEvents(state) {
  $('events').innerHTML = state.events.slice().reverse().map((event) => `
    <div class="event ${esc(event.kind)}"><time>D${event.day} ${esc(event.time)}</time><span>${esc(event.message)}</span></div>`).join('');
}

function renderReflections(state) {
  const reflections = state.analysis.reflections;
  if (!reflections.length) {
    $('reflections').innerHTML = '<div class="empty">بازتاب خودکار پس از جمع‌آوری مشاهده‌های کافی ظاهر می‌شود.</div>';
    return;
  }
  const names = new Map(state.agents.map((agent) => [agent.id, agent.name]));
  $('reflections').innerHTML = reflections.slice().reverse().slice(0, 8).map((item) => `
    <article class="reflection"><div class="reflection-top"><span>${esc(names.get(item.agent) || item.agent)} · ${item.mode === 'manual' ? 'دستی' : 'خودکار'}</span><span>#${item.id} · D${item.day} ${esc(item.time)}</span></div><p>${esc(item.content)}</p><small>${item.source_ids.length ? `شواهد: ${item.source_ids.map((id) => `#${id}`).join('، ')}` : 'بدون ارجاع'}</small></article>`).join('');
}

function renderAnalysis(state) {
  const report = state.analysis;
  const totals = report.totals;
  const features = report.features;
  const metrics = [['گفت‌وگو', totals.dialogues], ['بازتاب', totals.reflections], ['رویداد', totals.world_events], ['اقدام کامل', totals.actions_completed]];
  $('analysis').innerHTML = metrics.map(([label, value]) => `<div class="metric"><b>${value}</b><span>${esc(label)}</span></div>`).join('');
  const select = $('event-type');
  if (select.options.length !== state.event_catalog.length) {
    select.innerHTML = state.event_catalog.map((item) => `<option value="${esc(item.id)}" title="${esc(item.message)}">${esc(item.title)}</option>`).join('');
  }
  if (!state.event_catalog.some((item) => item.id === selectedEventType)) selectedEventType = state.event_catalog[0].id;
  select.value = selectedEventType;
  const toggle = $('random-toggle');
  toggle.classList.toggle('enabled', features.random_events);
  toggle.textContent = features.random_events ? 'خودکار: روشن' : 'خودکار: خاموش';
  toggle.setAttribute('aria-pressed', String(features.random_events));
  toggle.title = `هر ${features.random_event_interval_ticks} تیک • احتمال ${Math.round(features.random_event_probability * 100)}٪ • seed: ${features.random_event_seed ?? 'random'}`;
  if (!report.world_events.length) {
    $('world-events').innerHTML = '<div class="empty">هنوز رویدادی رخ نداده است. یک رویداد را دستی اجرا کنید یا خودکار را روشن بگذارید.</div>';
    return;
  }
  $('world-events').innerHTML = report.world_events.slice().reverse().slice(0, 5).map((item) => `
    <div class="world-event"><span>${esc(item.title)} <small>${item.source === 'manual' ? 'دستی' : 'تصادفی'}${item.affected_agents.length ? ` • اثر روی ${item.affected_agents.map((id) => esc(state.agents.find((agent) => agent.id === id)?.name || id)).join('، ')}` : ' • بدون ایجنت در محل'}</small></span><time>D${item.day} ${esc(item.time)}</time></div>`).join('');
}

function render(state) {
  latest = state;
  renderClock(state);
  renderMap(state);
  renderAgents(state);
  renderDialogues(state);
  renderMemories(state);
  renderReflections(state);
  renderAnalysis(state);
  renderEvents(state);
}

async function fetchState() {
  try {
    const response = await fetch('./api/state', { cache: 'no-store' });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    render(await response.json());
    setConnection(true);
  } catch (error) {
    const wasOnline = lastConnection === true;
    setConnection(false);
    if (wasOnline) toast('ارتباط با شبیه‌سازی قطع شد.');
  }
}

async function control(action, extra = {}) {
  try {
    const response = await fetch('./api/control', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action, ...extra }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
    render(data);
    setConnection(true);
    if (action === 'demo') toast('دو گفتگو و یادآوری حافظه آماده است.');
    if (action === 'talk') toast('گفت‌وگو شروع شد.');
    if (action === 'event') toast('رویداد دانشگاه اجرا شد.');
    if (action === 'reflect') toast('بازتاب ایجنت ثبت شد.');
    if (action === 'random_events') toast(extra.enabled ? 'رویدادهای خودکار روشن شدند.' : 'رویدادهای خودکار خاموش شدند.');
  } catch (error) {
    toast(error.message || 'درخواست انجام نشد.');
  }
}

$('play').addEventListener('click', () => control(latest?.running ? 'pause' : 'play'));
$('step').addEventListener('click', () => control('step', { count: 1 }));
$('reset').addEventListener('click', () => control('reset'));
$('demo').addEventListener('click', () => control('demo'));
$('talk').addEventListener('click', () => control('talk', { speaker: 'aria', listener: 'sara', topic: 'پروژه گروهی', message: 'برای پروژه با هم کار کنیم؟' }));
$('reflect').addEventListener('click', () => control('reflect', { agent: selectedMemoryAgent }));
$('trigger-event').addEventListener('click', () => control('event', { event: selectedEventType }));
$('random-toggle').addEventListener('click', () => {
  if (latest) control('random_events', { enabled: !latest.analysis.features.random_events });
});
$('memory-agent').addEventListener('change', (event) => {
  selectedMemoryAgent = event.target.value;
  if (latest) renderMemories(latest);
});
$('event-type').addEventListener('change', (event) => { selectedEventType = event.target.value; });

fetchState();
setInterval(fetchState, 1000);
