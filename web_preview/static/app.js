const $ = (id) => document.getElementById(id);
let latest = null;
let selectedMemoryAgent = 'aria';
let selectedEventType = 'guest_lecture';
let selectedBuyer = 'aria';
let selectedItem = 'food';
let selectedSpeaker = 'aria';
let selectedListener = 'sara';
let selectedAcademicAgent = 'aria';
let selectedAcademicGoal = '';
let selectedAcademicCourse = '';
let selectedAcademicTask = '';
let lastConnection = null;
let controlSequence = 0;
let pendingControls = 0;

const colors = {
  classroom: '#1d4ed8', library: '#eab308', office: '#a855f7', cafeteria: '#22c55e',
  yard: '#06b6d4', dorm: '#f43f5e', corridor: '#64748b', wall: '#334155',
};
const needLabels = { energy: 'انرژی', hunger: 'گرسنگی', focus: 'تمرکز', social: 'اجتماع' };
const toneLabels = { positive: 'مثبت', neutral: 'خنثی', negative: 'منفی' };
const locationLabels = { cafeteria: 'کافه‌تریا', library: 'کتابخانه' };
const shopTitles = { food: 'غذا', coffee: 'قهوه', snack: 'میان‌وعده', book: 'کتاب' };
const academicStatuses = { pending: 'در انتظار', overdue: 'عقب‌افتاده', submitted: 'تحویل شده', taken: 'شرکت کرده', late: 'با تأخیر' };
const academicActions = { attend_class: 'کلاس', submit_assignment: 'تحویل تکلیف', take_exam: 'امتحان', office_hours: 'مشاوره' };
const academicKinds = { study: 'مطالعه', class: 'کلاس', assignment: 'تکلیف', exam: 'امتحان', office_hours: 'مشاوره', goal: 'هدف' };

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
  $('hero-label').textContent = `LIVE SIMULATION / DAY ${state.clock.day}`;
  $('clock-time').textContent = state.clock.time;
  $('clock-meta').textContent = `Day ${state.clock.day} · Tick ${state.clock.tick}`;
  const chip = $('status-chip');
  chip.classList.toggle('running', state.running);
  chip.innerHTML = `<span></span><b>${state.running ? 'در حال اجرا' : 'متوقف'}</b>`;
  $('play').innerHTML = state.running ? '<span>⏸</span> توقف' : '<span>▶</span> شروع';
  $('talk').disabled = state.agents.length < 2;
  const speaker = $('speaker');
  const listener = $('listener');
  if (speaker.options.length !== state.agents.length) {
    const options = state.agents.map((agent) => `<option value="${esc(agent.id)}">${esc(agent.name)}</option>`).join('');
    speaker.innerHTML = options;
    listener.innerHTML = options;
  }
  if (!state.agents.some((agent) => agent.id === selectedSpeaker)) selectedSpeaker = state.agents[0].id;
  if (selectedListener === selectedSpeaker || !state.agents.some((agent) => agent.id === selectedListener)) {
    selectedListener = state.agents.find((agent) => agent.id !== selectedSpeaker)?.id || '';
  }
  speaker.value = selectedSpeaker;
  listener.value = selectedListener;
  for (const option of listener.options) option.disabled = option.value === selectedSpeaker;
  speaker.disabled = state.agents.length < 2;
  listener.disabled = state.agents.length < 2;
  $('talk-tone').disabled = state.agents.length < 2;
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
  if (action && action.kind === 'buy' && action.item) return `buy → ${shopTitles[action.item] || action.item}`;
  if (action && academicActions[action.kind]) return `${academicActions[action.kind]}${action.course ? ` → ${action.course}` : ''}`;
  if (agent.queued_purchase) return `خرید در صف: ${shopTitles[agent.queued_purchase.item] || agent.queued_purchase.item}`;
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
      <div class="agent-goal">هدف: ${esc(agent.goal)} • Planner: ${esc(agent.planner)}${state.features.economy ? ` • پول: <b>${agent.money}</b>` : ''}</div>
      ${agent.academic ? `<div class="agent-academic">تحصیلی: ${esc(agent.academic.goal_title)} • ${Object.entries(agent.academic.courses).map(([key, value]) => `${esc(key)} ${value}/100`).join('، ')}</div>` : ''}
      ${state.features.economy ? `<div class="inventory">موجودی: ${Object.entries(agent.inventory).map(([key, value]) => `${esc(shopTitles[key] || key)} × ${value}`).join('، ') || 'خالی'}</div>` : ''}
      ${agent.queued_purchase ? `<div class="inventory queued">خرید در صف: ${esc(shopTitles[agent.queued_purchase.item] || agent.queued_purchase.item)}</div>` : ''}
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
      <div class="dialogue-top"><span>${esc(item.topic)} • ${esc(toneLabels[item.tone] || 'مثبت')}</span>${item.memory_ids.length ? `<span class="memory-ref">memory ${item.memory_ids.map((id) => `#${id}`).join(' ')}</span>` : '<span>گفت‌وگوی جدید</span>'}</div>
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
  const metrics = [['گفت‌وگو', totals.dialogues], ['بازتاب', totals.reflections], ['رویداد', totals.world_events], ['اقدام کامل', totals.actions_completed], ['روابط', totals.social_interactions], ['تغییر رابطه', totals.relationship_changes], ['خرید', totals.purchases], ['هزینه', totals.money_spent]];
  if (state.academic?.enabled) metrics.push(['مطالعه', totals.academic_study_sessions], ['کلاس', totals.academic_classes], ['تکلیف', totals.academic_assignments], ['امتحان', totals.academic_exams]);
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

function renderRelationships(state) {
  const node = $('relationships');
  if (!state.features.social) { node.innerHTML = '<div class="empty">روابط و اعتماد غیرفعال است.</div>'; return; }
  const names = new Map(state.agents.map((agent) => [agent.id, agent.name]));
  const rows = state.agents.flatMap((agent) => Object.entries(agent.relationships).map(([other, relation]) => `
    <div class="relationship ${esc(relation.status)}"><span><b>${esc(agent.name)}</b> → ${esc(names.get(other) || other)} <small>${esc(relation.label)}</small></span><span>تمایل ${relation.affinity} · اعتماد ${relation.trust} · ${relation.interactions} گفتگو</span></div>`));
  node.innerHTML = rows.join('') || '<div class="empty">برای مشاهدهٔ روابط، دست‌کم دو ایجنت لازم است.</div>';
}

function renderAcademics(state) {
  const controls = ['academic-agent', 'academic-goal', 'set-goal', 'academic-course', 'attend-class', 'academic-task', 'study', 'submit-assignment', 'take-exam', 'office-hours'];
  if (!state.academic?.enabled) {
    controls.forEach((id) => { $(id).disabled = true; });
    for (const id of ['academic-progress', 'academic-timetable', 'academic-tasks', 'academic-history']) $(id).innerHTML = '<div class="empty">اهداف تحصیلی غیرفعال است.</div>';
    return;
  }
  const agentSelect = $('academic-agent');
  if (agentSelect.options.length !== state.agents.length) agentSelect.innerHTML = state.agents.map((agent) => `<option value="${esc(agent.id)}">${esc(agent.name)}</option>`).join('');
  if (!state.agents.some((agent) => agent.id === selectedAcademicAgent)) selectedAcademicAgent = state.agents[0].id;
  agentSelect.value = selectedAcademicAgent;
  agentSelect.disabled = false;
  const agent = state.agents.find((item) => item.id === selectedAcademicAgent);
  const progress = agent.academic;
  if (!progress) return;
  const goalSelect = $('academic-goal');
  if (goalSelect.dataset.agent !== agent.id || goalSelect.options.length !== agent.academic_goals.length) {
    goalSelect.innerHTML = agent.academic_goals.map((goal) => `<option value="${esc(goal.id)}">${esc(goal.title)}</option>`).join('');
    goalSelect.dataset.agent = agent.id;
  }
  if (!agent.academic_goals.some((goal) => goal.id === selectedAcademicGoal)) selectedAcademicGoal = progress.goal || agent.academic_goals[0]?.id || '';
  goalSelect.value = selectedAcademicGoal;
  goalSelect.disabled = !agent.academic_goals.length;
  $('set-goal').disabled = !selectedAcademicGoal;
  const courseSelect = $('academic-course');
  if (courseSelect.dataset.agent !== agent.id || courseSelect.options.length !== agent.academic_timetable.length) {
    courseSelect.innerHTML = agent.academic_timetable.map((course) => `<option value="${esc(course.id)}">${esc(course.title)}</option>`).join('');
    courseSelect.dataset.agent = agent.id;
  }
  if (!agent.academic_timetable.some((course) => course.id === selectedAcademicCourse)) selectedAcademicCourse = agent.academic_timetable[0]?.id || '';
  courseSelect.value = selectedAcademicCourse;
  courseSelect.disabled = !selectedAcademicCourse;
  const course = agent.academic_timetable.find((item) => item.id === selectedAcademicCourse);
  $('attend-class').disabled = !course || course.attended;
  $('attend-class').title = course ? `${course.start}–${course.end}${course.active ? ' • اکنون' : ' • خارج از ساعت کلاس'}` : '';
  const taskSelect = $('academic-task');
  if (taskSelect.dataset.agent !== agent.id || taskSelect.options.length !== agent.academic_tasks.length) {
    taskSelect.innerHTML = agent.academic_tasks.map((task) => `<option value="${esc(task.id)}">${esc(task.title)}</option>`).join('');
    taskSelect.dataset.agent = agent.id;
  }
  if (!agent.academic_tasks.some((task) => task.id === selectedAcademicTask)) selectedAcademicTask = agent.academic_tasks[0]?.id || '';
  taskSelect.value = selectedAcademicTask;
  taskSelect.disabled = !selectedAcademicTask;
  const task = agent.academic_tasks.find((item) => item.id === selectedAcademicTask);
  $('study').disabled = !selectedAcademicTask && !selectedAcademicCourse;
  $('submit-assignment').disabled = !task || task.kind !== 'assignment' || !['pending', 'overdue'].includes(task.status) || !task.ready;
  $('take-exam').disabled = !task || task.kind !== 'exam' || !['pending', 'overdue'].includes(task.status) || !task.available;
  $('office-hours').disabled = agent.id !== 'karimi' || progress.office_days.includes(state.clock.day);
  const courseEntries = Object.entries(progress.courses);
  $('academic-progress').innerHTML = `<div class="academic-goal"><b>${esc(progress.goal_title)}</b><small>مطالعه ${progress.study_sessions} • حضور ${progress.attendance.length} • تدریس ${progress.teaching_sessions} • مشاوره ${progress.office_sessions}</small></div>` +
    courseEntries.map(([id, value]) => `<div class="academic-course"><span>${esc(id)}</span><b>${value}/100</b><div class="academic-track"><i style="width:${value}%"></i></div></div>`).join('');
  $('academic-timetable').innerHTML = agent.academic_timetable.map((item) => `<div class="academic-row ${item.active ? 'active' : ''}"><span><b>${esc(item.title)}</b><small>${esc(item.location)}</small></span><span><bdi dir="ltr">${esc(item.start)}–${esc(item.end)}</bdi> <small>${item.attended ? 'حاضر' : item.active ? 'اکنون' : 'روزانه'}</small></span></div>`).join('') || '<div class="empty">کلاسی برای این ایجنت ثبت نشده است.</div>';
  $('academic-tasks').innerHTML = agent.academic_tasks.map((item) => `<div class="academic-row ${esc(item.status)}"><span><b>${esc(item.title)}</b><small>روز ${item.due_day} • <bdi dir="ltr">${esc(item.due_time)}</bdi></small></span><span>${item.readiness ?? 0}/${item.target} <small>${esc(academicStatuses[item.status] || item.status)}${item.grade != null ? ` • ${item.grade}` : item.score != null ? ` • ${item.score}` : ''}</small></span></div>`).join('') || '<div class="empty">تکلیف یا امتحانی برای استاد تعریف نشده است.</div>';
  const history = (state.analysis.academic?.history || []).filter((item) => item.agent === agent.id).slice(-5).reverse();
  $('academic-history').innerHTML = history.length ? history.map((item) => `<span>${esc(academicKinds[item.kind] || item.kind)}${item.course ? ` • ${esc(item.course)}` : ''}${item.value != null ? ` • ${item.value}` : ''}${item.late ? ' • تأخیر' : ''} <small><bdi dir="ltr">D${item.day} ${esc(item.time)}</bdi></small></span>`).join('') : '<div class="empty">هنوز فعالیت تحصیلی ثبت نشده است.</div>';
}

function renderEconomy(state) {
  const buyer = $('buyer');
  if (buyer.options.length !== state.agents.length) buyer.innerHTML = state.agents.map((agent) => `<option value="${esc(agent.id)}">${esc(agent.name)}</option>`).join('');
  if (!state.agents.some((agent) => agent.id === selectedBuyer)) selectedBuyer = state.agents[0].id;
  buyer.value = selectedBuyer;
  const item = $('shop-item');
  if (item.options.length !== state.shop.length) item.innerHTML = state.shop.map((entry) => `<option value="${esc(entry.id)}">${esc(entry.title)} (${entry.price})</option>`).join('');
  if (!state.shop.some((entry) => entry.id === selectedItem)) selectedItem = state.shop[0].id;
  item.value = selectedItem;
  for (const control of [buyer, item, $('quantity'), $('buy')]) control.disabled = !state.features.economy;
  if (!state.features.economy) {
    $('shop').innerHTML = '<div class="empty">اقتصاد غیرفعال است.</div>';
    $('transactions').innerHTML = '';
    return;
  }
  $('shop').innerHTML = state.shop.map((entry) => `<div class="shop-entry"><span><b>${esc(entry.title)}</b> <small>${esc(locationLabels[entry.location] || entry.location)}</small></span><span>${entry.price} واحد پول</span></div>`).join('');
  const names = new Map(state.agents.map((agent) => [agent.id, agent.name]));
  $('transactions').innerHTML = state.transactions.length ? state.transactions.slice(0, 8).map((entry) => `<div class="transaction"><span>${esc(names.get(entry.agent) || entry.agent)} • ${esc(entry.title)} × ${entry.quantity} <small>موجودی ${entry.balance_after}</small></span><span>${entry.total} واحد • D${entry.day} ${esc(entry.time)}</span></div>`).join('') : '<div class="empty">هنوز خریدی ثبت نشده است.</div>';
}

function renderShowcase(state) {
  const panel = $('showcase-panel');
  const summary = state.showcase;
  panel.hidden = !summary;
  if (!summary) return;
  $('showcase-description').textContent = `نتیجهٔ نمایش قطعی • روز ${summary.clock.day}، ${summary.clock.time} • تیک ${summary.clock.tick} • حافظهٔ موقت`;
  const totals = summary.totals;
  const metrics = [['گفت‌وگو', totals.dialogues], ['بازتاب', totals.reflections], ['رویداد دستی', totals.manual_events], ['خرید', totals.purchases], ['کلاس', totals.academic_classes], ['تدریس', totals.academic_teaching_sessions], ['مطالعه', totals.academic_study_sessions], ['مشاوره', totals.academic_office_sessions], ['تکلیف', totals.academic_assignments], ['امتحان', totals.academic_exams], ['تأخیر', totals.academic_late_assignments + totals.academic_late_exams]];
  $('showcase-metrics').innerHTML = metrics.map(([label, value]) => `<div class="metric"><b>${value}</b><span>${esc(label)}</span></div>`).join('');
  $('showcase-students').innerHTML = summary.students.map((student) => `<div><b>${esc(student.name)}</b><span>تکلیف ${student.assignment}/100 • امتحان ${student.exam}/100</span></div>`).join('') + (summary.recall ? '<div class="showcase-recall"><b>یادآوری حافظه</b><span>سارا جملهٔ قبلی آریا را به یاد آورد.</span></div>' : '');
}

function render(state) {
  latest = state;
  renderClock(state);
  renderShowcase(state);
  renderMap(state);
  renderAgents(state);
  renderAcademics(state);
  renderDialogues(state);
  renderMemories(state);
  renderReflections(state);
  renderAnalysis(state);
  renderRelationships(state);
  renderEconomy(state);
  renderEvents(state);
}

async function fetchState() {
  if (pendingControls) return;
  const sequence = controlSequence;
  try {
    const response = await fetch('./api/state', { cache: 'no-store' });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    if (sequence !== controlSequence || pendingControls) return;
    render(data);
    setConnection(true);
  } catch (error) {
    if (sequence !== controlSequence || pendingControls) return;
    const wasOnline = lastConnection === true;
    setConnection(false);
    if (wasOnline) toast('ارتباط با شبیه‌سازی قطع شد.');
  }
}

async function control(action, extra = {}) {
  const sequence = ++controlSequence;
  pendingControls += 1;
  try {
    const response = await fetch('./api/control', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action, ...extra }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
    if (sequence !== controlSequence) return;
    render(data);
    setConnection(true);
    if (action === 'demo') toast('دو گفتگو و یادآوری حافظه آماده است.');
    if (action === 'showcase') toast('نمایش کامل آماده است؛ سه ایجنت، دو تکلیف و دو امتحان.');
    if (action === 'talk') toast('گفت‌وگو شروع شد.');
    if (action === 'buy') toast('خرید درخواست شد. در صورت نیاز ایجنت به فروشگاه می‌رود.');
    if (action === 'event') toast('رویداد دانشگاه اجرا شد.');
    if (action === 'reflect') toast('بازتاب ایجنت ثبت شد.');
    if (action === 'random_events') toast(extra.enabled ? 'رویدادهای خودکار روشن شدند.' : 'رویدادهای خودکار خاموش شدند.');
    if (action === 'set_goal') toast('هدف تحصیلی ثبت شد.');
    if (action === 'study') toast('مطالعه شروع شد.');
    if (action === 'attend_class') toast('حضور در کلاس شروع شد.');
    if (action === 'submit_assignment') toast('تکلیف تحویل داده شد.');
    if (action === 'take_exam') toast('امتحان شروع شد.');
    if (action === 'office_hours') toast('مشاوره شروع شد.');
  } catch (error) {
    if (sequence === controlSequence) toast(error.message || 'درخواست انجام نشد.');
  } finally {
    pendingControls -= 1;
  }
}

$('play').addEventListener('click', () => control(latest?.running ? 'pause' : 'play'));
$('step').addEventListener('click', () => control('step', { count: 1 }));
$('reset').addEventListener('click', () => control('reset'));
$('demo').addEventListener('click', () => control('demo'));
$('showcase').addEventListener('click', () => control('showcase'));
$('talk').addEventListener('click', () => {
  const tone = $('talk-tone').value;
  control('talk', { speaker: selectedSpeaker, listener: selectedListener, topic: 'پروژه گروهی',
                    message: tone === 'positive' ? 'برای پروژه با هم کار کنیم؟' : undefined, tone });
});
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
$('buyer').addEventListener('change', (event) => { selectedBuyer = event.target.value; });
$('shop-item').addEventListener('change', (event) => { selectedItem = event.target.value; });
$('speaker').addEventListener('change', (event) => { selectedSpeaker = event.target.value; if (latest) renderClock(latest); });
$('listener').addEventListener('change', (event) => { selectedListener = event.target.value; });
$('buy').addEventListener('click', () => control('buy', { agent: selectedBuyer, item: selectedItem, quantity: Number($('quantity').value) }));
$('academic-agent').addEventListener('change', (event) => {
  selectedAcademicAgent = event.target.value;
  selectedAcademicGoal = ''; selectedAcademicCourse = ''; selectedAcademicTask = '';
  if (latest) renderAcademics(latest);
});
$('academic-goal').addEventListener('change', (event) => { selectedAcademicGoal = event.target.value; });
$('academic-course').addEventListener('change', (event) => { selectedAcademicCourse = event.target.value; if (latest) renderAcademics(latest); });
$('academic-task').addEventListener('change', (event) => { selectedAcademicTask = event.target.value; if (latest) renderAcademics(latest); });
$('set-goal').addEventListener('click', () => control('set_goal', { agent: selectedAcademicAgent, goal: selectedAcademicGoal }));
$('attend-class').addEventListener('click', () => control('attend_class', { agent: selectedAcademicAgent, course: selectedAcademicCourse }));
$('study').addEventListener('click', () => control('study', { agent: selectedAcademicAgent, course: selectedAcademicCourse || undefined, task: selectedAcademicTask || undefined }));
$('submit-assignment').addEventListener('click', () => control('submit_assignment', { agent: selectedAcademicAgent, task: selectedAcademicTask }));
$('take-exam').addEventListener('click', () => control('take_exam', { agent: selectedAcademicAgent, task: selectedAcademicTask }));
$('office-hours').addEventListener('click', () => control('office_hours', { agent: selectedAcademicAgent }));

fetchState();
setInterval(fetchState, 1000);
