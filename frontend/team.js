'use strict';
/* Team layer: calls to the people who report to you, emergency alerts, and the CEO workforce view. */

// ---------------------------------------------------------------- sound (can be muted)
const soundOn = () => localStorage.getItem('ms_sound') !== 'off';
let audioCtx;
function beep(freq = 880, ms = 180, at = 0) {
  if (!soundOn()) return;
  try {
    audioCtx = audioCtx || new (window.AudioContext || window.webkitAudioContext)();
    const t0 = audioCtx.currentTime + at, o = audioCtx.createOscillator(), g = audioCtx.createGain();
    o.type = 'square'; o.frequency.value = freq;
    g.gain.setValueAtTime(0.0001, t0); g.gain.exponentialRampToValueAtTime(0.1, t0 + 0.02); g.gain.exponentialRampToValueAtTime(0.0001, t0 + ms / 1000);
    o.connect(g).connect(audioCtx.destination); o.start(t0); o.stop(t0 + ms / 1000 + 0.05);
  } catch { /* the browser blocked audio until the page is clicked */ }
}
const alarm = () => { for (let i = 0; i < 4; i++) { beep(960, 220, i * 0.5); beep(720, 220, i * 0.5 + 0.25); } };
const chime = () => { beep(660, 140); beep(880, 200, 0.18); };
const setSoundLabel = () => { const b = $('#sound'); if (b) b.textContent = soundOn() ? 'Sound on' : 'Muted'; };
const urgBadge = u => badge(u, u === 'emergency' ? 'crit' : u === 'urgent' ? 'warn' : 'info');

// ---------------------------------------------------------------- emergency banner and full-screen alert
async function refreshBanner() {
  const box = $('#sos-banner'); if (!box || !S.user) return;
  let list; try { list = await api('/emergency/alerts'); } catch { return; }
  if (!list.length) { box.hidden = true; box.innerHTML = ''; return; }
  const a = list[0];
  box.hidden = false;
  box.innerHTML = html`<a href="#/emergency"><strong>${list.length > 1 ? `${list.length} active emergencies` : 'Active emergency'}</strong>
    <span>${a.label} at ${a.location}${list.length > 1 ? ' and more' : ''}</span><span>${a.responding + a.on_scene} responding</span></a>`.s;
}
let sosTimer = null;
function closeSos() { $('#sos')?.remove(); clearInterval(sosTimer); sosTimer = null; }
function showSos(ev) {
  closeSos();
  const el = document.createElement('div');
  el.id = 'sos'; el.dataset.id = ev.alert_id; el.setAttribute('role', 'alertdialog'); el.setAttribute('aria-label', 'Emergency alert');
  el.innerHTML = html`<div class="sos-card"><div class="sos-code">${ev.label}</div><div class="sos-loc">${ev.location}</div>
    <p>Raised by ${ev.from_name}${ev.details ? ': ' + ev.details : ''}</p><p class="sos-pt" id="sos-pt"></p>
    <div class="sos-actions">${btn('Responding, ETA 2 min', 'alert-respond', { id: ev.alert_id, status: 'responding', eta: 2 })}${btn('ETA 5 min', 'alert-respond', { id: ev.alert_id, status: 'responding', eta: 5 })}${btn('I am on scene', 'alert-respond', { id: ev.alert_id, status: 'on_scene' })}</div>
    <div class="sos-actions small">${btn('Open emergency board', 'sos-open', {}, 'ghost')}${btn('Dismiss for now', 'sos-dismiss', {}, 'ghost')}</div></div>`.s;
  document.body.append(el);
  $('button', el).focus();
  alarm(); sosTimer = setInterval(alarm, 10000);
  api('/emergency/alerts').then(l => { const a = l.find(x => x.id === ev.alert_id); if (a && a.patient_name && $('#sos-pt')) $('#sos-pt').textContent = `Patient: ${a.patient_name} (${a.patient_mrn})`; }).catch(() => {});
}
function showCall(ev) {
  $('#callcard')?.remove();
  const el = document.createElement('div');
  el.id = 'callcard'; el.className = 'callcard ' + ev.urgency; el.setAttribute('role', 'alert');
  el.innerHTML = html`<div class="ring" aria-hidden="true"></div><div class="who"><strong>${ev.from_name} is calling you</strong><p>${ev.message}</p>${ev.location ? html`<small>Location: ${ev.location}</small>` : ''}</div>
    <div class="row">${btn('Acknowledge', 'call-ack', { id: ev.call_id }, 'sm primary')}${btn('Later', 'call-dismiss', {}, 'sm ghost')}</div>`.s;
  document.body.append(el);
  if (ev.urgency === 'emergency') alarm(); else chime();
}
function onTeamEvent(ev) {
  if (ev.topic === 'call') { updateBell(); showCall(ev); }
  else if (ev.topic === 'call_update') toast(ev.text);
  else if (ev.topic === 'emergency') { showSos(ev); refreshBanner(); updateBell(); }
  else if (ev.topic === 'emergency_board') {
    refreshBanner();
    if (ev.state === 'resolved' && $('#sos')?.dataset.id === String(ev.alert_id)) { closeSos(); toast(ev.text); }
  }
}
function updateDutyButton() {
  const b = $('#duty'); if (!b || !S.user) return;
  const off = S.user.on_duty === false; b.textContent = off ? 'Off duty' : 'On duty'; b.dataset.state = off ? 'off' : 'on';
}
async function startTeamLayer() {
  setSoundLabel(); updateDutyButton(); refreshBanner();
  try {  // anything addressed to me while I was away
    const [calls, alerts] = await Promise.all([api('/staff/calls?box=inbox&status=sent'), api('/emergency/alerts')]);
    const mine = alerts.find(a => a.my_status === 'notified');
    if (mine) showSos({ alert_id: mine.id, label: mine.label, location: mine.location, from_name: mine.raised_by_name, details: mine.details });
    else if (calls.length) { const c = calls[0]; showCall({ call_id: c.id, from_name: c.from_name, message: c.message, location: c.location, urgency: c.urgency }); }
  } catch { /* not signed in any more */ }
}

// ---------------------------------------------------------------- actions
Object.assign(ACTIONS, {
  sound: () => { localStorage.setItem('ms_sound', soundOn() ? 'off' : 'on'); setSoundLabel(); if (soundOn()) chime(); },
  duty: async () => {
    const u = await api('/staff/me/duty', { method: 'POST', json: { on_duty: S.user.on_duty === false } });
    S.user.on_duty = u.on_duty; updateDutyButton(); toast(u.on_duty ? 'You are on duty.' : 'You are off duty. Routine calls will not reach you.'); route();
  },
  'call-ack': async d => { await api(`/staff/calls/${d.id}/acknowledge`, { method: 'POST' }); $('#callcard')?.remove(); toast('Call acknowledged'); updateBell(); route(); },
  'call-done': async d => { await api(`/staff/calls/${d.id}/complete`, { method: 'POST' }); route(); },
  'call-dismiss': () => $('#callcard')?.remove(),
  'alert-respond': async d => {
    await api(`/emergency/alerts/${d.id}/respond`, { method: 'POST', json: d.eta ? { status: d.status, eta_min: Number(d.eta) } : { status: d.status } });
    closeSos(); toast(d.status === 'on_scene' ? 'Marked as on scene' : 'Marked as responding'); refreshBanner(); route();
  },
  'sos-dismiss': () => closeSos(),
  'sos-open': () => { closeSos(); location.hash = '#/emergency'; },
  'wf-view': d => { UI.wfPos = d.position; UI.wfDept = d.dept; UI.tabs.wf = 'directory'; route(); },
  'wf-clear': () => { UI.wfPos = UI.wfDept = UI.wfRole = UI.wfQ = ''; route(); },
  'req-delete': async d => { if (!confirm(`Remove the requirement for ${d.position}?`)) return; await api(`/staff/requirements/${d.id}`, { method: 'DELETE' }); toast('Requirement removed'); route(); },
});
document.addEventListener('input', e => {
  if (!e.target.matches('[data-wfsearch]')) return;
  UI.wfQ = e.target.value; const box = $('#wftable'); if (box && WF.cache) box.innerHTML = wfTable(WF.cache).s;
});

// ---------------------------------------------------------------- forms
const CODE_OPTIONS = [['code_blue', 'Code Blue: cardiac or respiratory arrest'], ['rapid_response', 'Rapid response: patient getting worse'], ['stroke', 'Stroke alert'],
  ['trauma', 'Trauma alert'], ['fire', 'Fire'], ['security', 'Security'], ['other', 'Other emergency']].map(([v, t]) => opt(v, t));
const userOpts = async (skip) => [opt('', 'No manager'), ...(await api('/admin/users')).filter(u => u.id !== skip).map(u => opt(u.id, `${u.full_name}${u.position ? ', ' + u.position : ''}`))];
Object.assign(FORMS, {
  call: {
    title: c => `Call ${c.name}`, submit: 'Call now',
    fields: () => [
      { name: 'message', label: 'Message', required: true, full: true, placeholder: 'Please come to ICU bed 3' },
      { name: 'urgency', label: 'Urgency', type: 'select', options: [opt('routine', 'Routine'), opt('urgent', 'Urgent'), opt('emergency', 'Emergency, even if off duty')] },
      { name: 'location', label: 'Where', placeholder: 'Ward, room or bed' }],
    run: async (v, c) => { await api('/staff/calls', { method: 'POST', json: { ...v, to_user_id: c.to_user_id } }); closeModal(); toast(`${c.name} has been called`); route(); },
  },
  alert: {
    title: 'Raise emergency alert', submit: 'Send emergency alert',
    fields: async c => [
      { name: 'code_type', label: 'Type of emergency', type: 'select', options: CODE_OPTIONS, required: true, full: true },
      { name: 'patient_id', label: 'Patient, if this is about a case', type: 'select', full: true, value: c.patient_id, options: [opt('', 'No patient'), ...await patientOpts()] },
      { name: 'location', label: 'Location', full: true, placeholder: 'Ward, room or bed', hint: 'Leave blank to use the patient\'s bed when they are admitted.' },
      { name: 'details', label: 'What is happening', type: 'textarea', full: true },
      { name: 'audience', label: 'Who to alert', type: 'select', full: true, options: [opt('clinical', 'All on-duty doctors and nurses'), opt('team', 'Only the people who report to me'), opt('everyone', 'Everyone on duty')] },
      { name: 'confirm', label: 'I confirm this is a real emergency', type: 'checkbox' }],
    run: async v => {
      if (!v.confirm) throw new Error('Tick the box to confirm this is a real emergency.');
      const a = await api('/emergency/alerts', { method: 'POST', json: v });
      closeModal(); toast(`${a.label} sent to ${a.notified} people`, 'warn'); if (location.hash === '#/emergency') route(); else location.hash = '#/emergency'; refreshBanner();
    },
  },
  resolve: {
    title: c => `Resolve: ${c.label}`, submit: 'Mark resolved',
    fields: () => [{ name: 'outcome', label: 'Outcome', type: 'textarea', full: true, placeholder: 'Patient stabilised and moved to ICU' }],
    run: async (v, c) => { await api(`/emergency/alerts/${c.id}/resolve`, { method: 'POST', json: v }); closeModal(); toast('Emergency resolved'); refreshBanner(); route(); },
  },
  user: {
    title: 'Add staff account', submit: 'Create account',
    fields: async () => [
      { name: 'full_name', label: 'Full name', required: true, full: true }, { name: 'email', label: 'Email', type: 'email', required: true },
      { name: 'role', label: 'Role', type: 'select', required: true, options: Object.entries(ROLE_LABEL).map(([k, t]) => opt(k, t)) },
      { name: 'position', label: 'Position (job title)', placeholder: 'Staff Nurse' }, { name: 'department', label: 'Department', placeholder: 'Nursing' },
      { name: 'manager_id', label: 'Reports to', type: 'select', full: true, options: await userOpts() },
      { name: 'password', label: 'Temporary password', type: 'password', required: true, full: true, hint: 'At least 8 characters.' }],
    run: async v => { await api('/auth/register', { method: 'POST', json: v }); done('Account created'); },
  },
  staffEdit: {
    title: c => `Position and reporting line: ${c.name}`, submit: 'Save',
    fields: async c => [
      { name: 'position', label: 'Position', value: c.position }, { name: 'department', label: 'Department', value: c.department },
      { name: 'manager_id', label: 'Reports to', type: 'select', full: true, value: c.manager_id, options: await userOpts(c.id) }],
    run: async (v, c) => {
      const body = { position: v.position, department: v.department };
      if (v.manager_id) body.manager_id = v.manager_id; else body.clear_manager = true;
      await api(`/admin/users/${c.id}`, { method: 'PATCH', json: body }); done('Saved');
    },
  },
  requirement: {
    title: 'Add position requirement', submit: 'Add requirement',
    fields: () => [
      { name: 'position', label: 'Position', required: true, placeholder: 'Staff Nurse' }, { name: 'department', label: 'Department', required: true, placeholder: 'Nursing' },
      { name: 'required_count', label: 'People needed', type: 'number', min: 0, required: true, full: true },
      { name: 'qualification', label: 'Qualification and experience required', type: 'textarea', full: true, placeholder: 'B.Sc Nursing, state registration, 2 years in ICU' }],
    run: async v => { await api('/staff/requirements', { method: 'POST', json: v }); done('Requirement added'); },
  },
  requirementEdit: {
    title: c => `${c.position}, ${c.department}`, submit: 'Save',
    fields: c => [{ name: 'required_count', label: 'People needed', type: 'number', min: 0, required: true, value: c.required_count, full: true },
      { name: 'qualification', label: 'Qualification and experience required', type: 'textarea', full: true, value: c.qualification }],
    run: async (v, c) => { await api(`/staff/requirements/${c.id}`, { method: 'PATCH', json: v }); done('Requirement updated'); },
  },
});

// ---------------------------------------------------------------- team calls
const teamTable = team => table(['Name', 'Position', 'Department', 'Duty', ''], team.map(u => [u.full_name, u.position || ROLE_LABEL[u.role], u.department || '–',
  u.on_duty ? badge('On duty', 'ok') : badge('Off duty'), formBtn('Call', 'call', { to_user_id: u.id, name: u.full_name }, 'sm primary')]));

PAGES.calls = async () => {
  const [team, inbox, sent] = await Promise.all([api('/staff/team'), api('/staff/calls?box=inbox'), api('/staff/calls?box=sent')]);
  const off = S.user.on_duty === false;
  const inRow = c => [c.from_name, c.message, c.location || '–', urgBadge(c.urgency), html`<span class="clock mono" data-since="${c.created_at}">--:--</span>`,
    c.status === 'sent' ? btn('Acknowledge', 'call-ack', { id: c.id }, 'sm primary') : c.status === 'acknowledged' ? btn('Done', 'call-done', { id: c.id }, 'sm') : badge('Completed', 'ok')];
  const stBadge = s => badge(s, { sent: 'warn', acknowledged: 'info', completed: 'ok' }[s]);
  return {
    title: 'Team calls',
    actions: btn(off ? 'Go on duty' : 'Go off duty', 'duty', {}, off ? 'primary' : ''),
    body: html`${off ? html`<div class="allergy" role="status">You are off duty. Only emergency calls reach you.</div>` : ''}
      ${team.length ? panel(`People who report to you (${team.length})`, teamTable(team)) : ''}
      ${panel('Calls to you', inbox.length ? table(['From', 'Message', 'Where', 'Urgency', 'Ago', ''], inbox.map(inRow)) : empty('No calls. When someone you report to calls you, it appears here and as a pop-up.'))}
      ${panel('Calls you made', sent.length ? table(['To', 'Message', 'Urgency', 'Status', 'Sent', ''], sent.map(c => [c.to_name, c.message, urgBadge(c.urgency), stBadge(c.status), fmtDT(c.created_at),
        c.status === 'completed' ? '' : btn('Close', 'call-done', { id: c.id }, 'sm ghost')])) : empty(team.length ? 'You have not called anyone yet. Use Call beside a name above.' : 'Only people with others reporting to them can make calls. An administrator sets reporting lines.'))}`,
  };
};

// ---------------------------------------------------------------- emergency board
PAGES.emergency = async () => {
  const [active, past] = await Promise.all([api('/emergency/alerts'), api('/emergency/alerts?status=resolved&limit=10')]);
  const canRaise = can(['doctor', 'nurse', 'receptionist', 'ceo']);
  const card = a => html`<article class="sosboard" data-key="a${a.id}-${a.responding}-${a.on_scene}">
    <header><div><h2>${a.label}</h2><div class="sos-loc2">${a.location}</div></div><div class="meta">Raised by ${a.raised_by_name}<br><b class="clock mono" data-since="${a.raised_at}">--:--</b></div></header>
    <div class="pad">${a.patient_name ? html`<p><strong>${patientLink(a.patient_id, a.patient_name)}</strong> <span class="mono muted">${a.patient_mrn}</span></p>` : ''}
      ${a.details ? html`<p>${a.details}</p>` : ''}
      <div class="row"><span class="badge">${a.notified} alerted</span><span class="badge info">${a.responding} responding</span><span class="badge ok">${a.on_scene} on scene</span>
        ${a.first_response_sec != null ? html`<span class="muted">first response after ${a.first_response_sec}s</span>` : html`<span class="badge crit">nobody has responded yet</span>`}</div>
      ${a.responders.length ? html`<ul class="responders">${a.responders.map(r => html`<li><strong>${r.name}</strong> ${r.position || ''} ${badge(r.status === 'on_scene' ? 'on scene' : 'responding' + (r.eta_min != null ? `, ETA ${r.eta_min} min` : ''), r.status === 'on_scene' ? 'ok' : 'info')}</li>`)}</ul>` : ''}
      <div class="row" style="margin-top:.8rem">
        ${a.my_status ? html`${btn('Responding, ETA 2 min', 'alert-respond', { id: a.id, status: 'responding', eta: 2 }, 'sm primary')}${btn('ETA 5 min', 'alert-respond', { id: a.id, status: 'responding', eta: 5 }, 'sm')}${btn('On scene', 'alert-respond', { id: a.id, status: 'on_scene' }, 'sm primary')}` : ''}
        ${a.can_resolve ? formBtn('Resolve', 'resolve', { id: a.id, label: a.label }, 'sm') : ''}</div></div></article>`;
  return {
    title: 'Emergency', refresh: 60000,
    actions: canRaise ? formBtn('Raise emergency alert', 'alert', {}, 'danger') : '',
    body: html`${active.length ? html`<div class="sosgrid">${active.map(card)}</div>` : panel('Active emergencies', empty('No active emergencies. If a patient needs urgent help, raise an alert and everyone on duty is told at once.'))}
      ${past.length ? panel('Recently resolved', table(['Emergency', 'Where', 'Raised by', 'First response', 'Outcome', 'Resolved'], past.map(a => [a.label, a.location, a.raised_by_name,
        a.first_response_sec != null ? `${a.first_response_sec}s` : 'none', a.outcome || '–', fmtDT(a.resolved_at)]))) : ''}`,
  };
};

// ---------------------------------------------------------------- CEO workforce
const WF = { cache: null };
const lc = s => (s || '').toLowerCase();
function wfTable(all) {
  const rows = all.filter(u => (!UI.wfPos || lc(u.position) === lc(UI.wfPos)) && (!UI.wfDept || lc(u.department) === lc(UI.wfDept)) && (!UI.wfRole || u.role === UI.wfRole)
    && (!UI.wfQ || [u.full_name, u.email, u.position].some(x => lc(x).includes(lc(UI.wfQ)))));
  return !rows.length ? empty('No workers match these filters.') : table(['Name', 'Position', 'Department', 'Role', 'Reports to', 'Duty', ''], rows.map(u => [
    html`<strong>${u.full_name}</strong><br><span class="muted">${u.email}</span>`, u.position || html`<span class="muted">Not set</span>`, u.department || '–', ROLE_LABEL[u.role], u.manager_name || '–',
    u.on_duty ? badge('On duty', 'ok') : badge('Off duty'), u.id === S.user.id ? '' : formBtn('Call', 'call', { to_user_id: u.id, name: u.full_name }, 'sm')]));
}
const orgNode = (u, kids, depth) => html`<li><details ${raw(depth < 2 ? 'open' : '')}><summary><span class="dot ${u.on_duty ? 'on' : 'off'}"></span><strong>${u.full_name}</strong>
  <span class="muted">${u.position || ROLE_LABEL[u.role]}${(kids[u.id] || []).length ? `, ${kids[u.id].length} direct report${kids[u.id].length > 1 ? 's' : ''}` : ''}</span></summary>
  ${(kids[u.id] || []).length ? html`<ul>${kids[u.id].map(k => orgNode(k, kids, depth + 1))}</ul>` : ''}</details></li>`;

PAGES.workforce = async () => {
  const tab = curTab('wf', 'requirements');
  const [sum, reqs, all] = await Promise.all([api('/staff/summary'), api('/staff/requirements'), api('/staff')]);
  WF.cache = all;
  const kpis = html`<div class="kpis">${kpiN('Workers', sum.workers)}${kpiN('On duty now', sum.on_duty, 'int', 'ok')}${kpiN('Open positions', sum.open_positions, 'int', sum.open_positions ? 'warn' : 'ok')}
    ${kpiN('Understaffed positions', sum.understaffed_positions, 'int', sum.understaffed_positions ? 'crit' : 'ok')}${kpiN('Workers with no position', sum.unassigned, 'int', sum.unassigned ? 'warn' : '')}</div>`;
  let inner, actions = '';
  if (tab === 'requirements') {
    actions = formBtn('Add position requirement', 'requirement', {}, 'primary');
    inner = panel('Position requirements: needed against filled', reqs.length ? table(['Position', 'Department', 'Needed', 'Filled', 'Status', 'Qualification', ''], reqs.map(r => {
      const pct = r.required_count ? Math.min(100, Math.round(r.filled / r.required_count * 100)) : 100;
      return [html`<strong>${r.position}</strong>`, r.department, r.required_count,
        html`<div class="meter ${r.status === 'understaffed' ? 'low' : ''}" title="${r.filled} of ${r.required_count}"><i style="width:${pct}%"></i></div><span class="mono">${r.filled}</span>`,
        r.status === 'understaffed' ? badge(`short by ${r.gap}`, 'crit') : r.status === 'fully staffed' ? badge('fully staffed', 'ok') : badge('over-staffed', 'warn'),
        html`<span class="muted">${r.qualification || '–'}</span>`,
        html`<div class="row">${btn('View workers', 'wf-view', { position: r.position, dept: r.department }, 'sm primary')}${formBtn('Edit', 'requirementEdit', r, 'sm')}${btn('Remove', 'req-delete', { id: r.id, position: r.position }, 'sm ghost')}</div>`];
    }), [2]) : empty('No requirements yet. Add the positions the hospital needs, with how many people and what qualification.'));
  } else if (tab === 'directory') {
    const uniq = k => [...new Set(all.map(u => u[k]).filter(Boolean))].sort();
    const sel = (key, label, items, cur) => html`<select data-change="${key}" aria-label="${label}" style="width:auto"><option value="">${label}</option>${items.map(i => html`<option value="${i.v}" ${raw(i.v === cur ? 'selected' : '')}>${i.t}</option>`)}</select>`;
    const filtered = UI.wfPos || UI.wfDept || UI.wfRole || UI.wfQ;
    inner = html`<div class="row" style="margin-bottom:1rem"><input class="search" type="search" data-wfsearch placeholder="Search name, email or position" value="${UI.wfQ || ''}" aria-label="Search workers">
      ${sel('wfPos', 'All positions', uniq('position').map(p => ({ v: p, t: p })), UI.wfPos)}${sel('wfDept', 'All departments', uniq('department').map(p => ({ v: p, t: p })), UI.wfDept)}
      ${sel('wfRole', 'All roles', Object.entries(ROLE_LABEL).map(([v, t]) => ({ v, t })), UI.wfRole)}${filtered ? btn('Clear filters', 'wf-clear', {}, 'sm ghost') : ''}</div>
      ${panel(UI.wfPos ? `${UI.wfPos}${UI.wfDept ? ', ' + UI.wfDept : ''}` : 'All workers', html`<div id="wftable">${wfTable(all)}</div>`)}`;
  } else {
    const kids = {}; all.forEach(u => { if (u.manager_id) (kids[u.manager_id] = kids[u.manager_id] || []).push(u); });
    const roots = all.filter(u => !u.manager_id || !all.some(x => x.id === u.manager_id));
    inner = panel('Reporting lines', html`<div class="pad"><ul class="org">${roots.sort((a, b) => (kids[b.id] || []).length - (kids[a.id] || []).length).map(r => orgNode(r, kids, 0))}</ul></div>`);
  }
  return { title: 'Workforce', actions, body: html`${kpis}${tabs('wf', [{ v: 'requirements', t: 'Positions and requirements' }, { v: 'directory', t: 'All workers' }, { v: 'org', t: 'Reporting lines' }], 'requirements')}${inner}` };
};
