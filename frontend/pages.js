'use strict';
/* One function per screen. Each returns { title, actions?, body, refresh? }. */
const PAGES = {};

const patientMap = async () => Object.fromEntries((await api('/patients?limit=200')).map(p => [p.id, p]));
const tabs = (key, items, def) => {
  const cur = UI.tabs[key] || def;
  return html`<div class="tabs" role="tablist">${items.map(i => html`<button class="tab ${i.v === cur ? 'active' : ''}" role="tab" aria-selected="${i.v === cur}" data-act="tab" data-key="${key}" data-v="${i.v}">${i.t}</button>`)}</div>`;
};
const curTab = (key, def) => UI.tabs[key] || def;
const priBadge = p => badge(`${p}: ${PRI[p]}`, p <= 2 ? 'crit' : p === 3 ? 'warn' : 'info');
const expiryBadge = d => {
  if (!d) return '–';
  const days = Math.round((new Date(d + 'T00:00') - new Date().setHours(0, 0, 0, 0)) / 864e5);
  return days < 0 ? badge('Expired ' + fmtDate(d), 'crit') : days <= 60 ? badge(`Expires in ${days} days`, 'warn') : fmtDate(d);
};

// ---------------------------------------------------------------- patients
async function patientTable() {
  const rows = await api('/patients?limit=100' + (UI.q ? '&q=' + encodeURIComponent(UI.q) : ''));
  if (!rows.length) return empty(UI.q ? `No patients match "${UI.q}". Check the spelling, or register a new patient.` : 'No patients yet. Register the first patient to get started.');
  return table(['MRN', 'Name', 'Age', 'Gender', 'Phone', 'Blood', 'Allergies'], rows.map(p => [
    html`<span class="mono">${p.mrn}</span>`, patientLink(p.id, p.full_name), ageOf(p.date_of_birth), p.gender, p.phone || '–', p.blood_group || '–',
    p.allergies ? badge(p.allergies, 'crit') : '–']));
}
PAGES.patients = async () => ({
  title: 'Patients',
  actions: can(['receptionist', 'doctor', 'nurse']) ? formBtn('Register patient', 'patient', {}, 'primary') : '',
  body: html`<div class="row" style="margin-bottom:1rem"><input class="search" type="search" placeholder="Search by name or MRN" data-search value="${UI.q}" aria-label="Search patients"></div>
    ${panel('All patients', html`<div id="ptable">${await patientTable()}</div>`)}`,
});

PAGES.patient = async id => {
  const p = await api(`/patients/${id}`);
  const clinical = can(['doctor', 'nurse']);
  const [tl, vit, sum] = clinical ? await Promise.all([api(`/patients/${id}/timeline`), api(`/patients/${id}/vitals`), api(`/patients/${id}/summary`)]) : [[], [], null];
  const ctx = { patient_id: p.id }, v = vit[0];
  const acts = [
    can(['doctor', 'nurse']) && formBtn('Record vitals', 'vitals', ctx, 'primary'),
    can(['doctor']) && formBtn('Prescribe', 'prescribe', ctx), can(['doctor']) && formBtn('Order lab test', 'labOrder', ctx),
    can(['receptionist', 'doctor', 'nurse']) && formBtn('Book appointment', 'appointment', ctx),
    can(['receptionist', 'doctor', 'nurse']) && formBtn('Add to queue', 'queue', ctx),
    can(['doctor', 'nurse', 'receptionist']) && formBtn('Admit', 'admit', ctx),
    can(['receptionist']) && formBtn('New invoice', 'invoice', ctx),
    can(['doctor', 'nurse', 'receptionist']) && formBtn('Raise emergency', 'alert', ctx, 'danger')];
  return {
    title: p.full_name,
    actions: html`${acts}`,
    body: html`
      ${p.allergies ? html`<div class="allergy" role="alert">Allergies: ${p.allergies}</div>` : ''}
      <section class="panel"><div class="pad row" style="gap:2.2rem">
        <div><span class="muted">MRN</span><br><span class="mono">${p.mrn}</span></div>
        <div><span class="muted">Age, gender</span><br>${ageOf(p.date_of_birth)}, ${p.gender}</div>
        <div><span class="muted">Date of birth</span><br>${fmtDate(p.date_of_birth)}</div>
        <div><span class="muted">Blood group</span><br>${p.blood_group || '–'}</div>
        <div><span class="muted">Phone</span><br>${p.phone || '–'}</div>
        <div><span class="muted">Emergency contact</span><br>${p.emergency_contact || '–'}</div></div></section>
      ${clinical ? html`<div class="cols"><div>
        ${panel('Timeline', tl.length ? html`<ul class="timeline">${tl.map(e => html`<li class="${e.type}" data-key="t${e.at}${e.title}"><time>${e.type === 'appointment' ? fmtLocal(e.at) : fmtDT(e.at)}</time><strong>${e.title}</strong>${e.detail ? html`<p>${e.detail}</p>` : ''}</li>`)}</ul>` : empty('Nothing recorded yet. Vitals, prescriptions, labs and visits will appear here.'))}
      </div><div>
        ${panel('Live monitor', v ? html`<div class="pad">${monitor(v)}<div class="row" style="margin-top:.8rem"><span class="news">NEWS2 ${v.news2_score}</span>${badge(v.risk_level + ' risk', riskTone(v.risk_level))}<span class="muted">recorded ${fmtDT(v.recorded_at)}</span></div>
          <div class="vgrid"><div><b>${v.resp_rate}</b><span>Breaths/min</span></div><div><b>${v.temperature_c}°C</b><span>Temperature</span></div><div><b>${v.on_oxygen ? 'Yes' : 'No'}</b><span>On oxygen</span></div></div></div>` : empty('No vitals recorded. Use Record vitals to start a NEWS2 early-warning score.'))}
        ${panel('Handover summary', html`<div class="pad summary">${sum.summary}</div>`)}
      </div></div>` : panel('Clinical record', empty('Timeline and vitals are visible to doctors and nurses.'))}`,
  };
};

// ---------------------------------------------------------------- home
const feedPanel = () => panel('Live activity', html`<ul class="feed" id="feed">${LIVE.feed.length ? LIVE.feed.map(feedItem) : html`<li class="feed-empty">Waiting for activity. Updates from every department appear here the moment they happen.</li>`}</ul>`);
const miniQueue = rows => rows.length ? table(['Token', 'Patient', 'Priority', 'Waiting'], rows.slice(0, 6).map(e => [
  html`<span class="mono">${e.token}</span>`, e.patient_name, priBadge(e.priority), html`<span class="clock mono" data-since="${e.created_at}">--:--</span>`])) : empty('No one is waiting. New walk-ins appear here.');
const watchTable = rows => rows.length ? table(['Patient', 'NEWS2', 'Risk', 'Recorded'], rows.map(w => [
  patientLink(w.patient_id, w.name), html`<b class="mono">${w.news2}</b>`, badge(w.risk, riskTone(w.risk)), fmtDT(w.recorded_at)])) : empty('No patients at medium or high risk. Scores appear after vitals are recorded.');

PAGES.home = async () => {
  const role = S.user.role, parts = S.user.full_name.split(' ');
  const first = /^(Dr|Mr|Ms|Mrs)\.?$/i.test(parts[0]) ? parts[0] + ' ' + parts[parts.length - 1] : parts[0];
  let body, actions = '';
  if (role === 'admin' || role === 'ceo') {
    const [d, ov, qs, wf] = await Promise.all([api('/dashboard'), api('/analytics/overview?days=14'), safe(api('/queue/stats')), role === 'ceo' ? safe(api('/staff/summary')) : null]);
    if (role === 'ceo') actions = html`<a class="btn primary" href="#/workforce">Workforce</a>`;
    body = html`${wf ? html`<div class="kpis">${kpiN('Workers', wf.workers)}${kpiN('On duty now', wf.on_duty, 'int', 'ok')}${kpiN('Open positions', wf.open_positions, 'int', wf.open_positions ? 'warn' : 'ok')}${kpiN('Understaffed positions', wf.understaffed_positions, 'int', wf.understaffed_positions ? 'crit' : 'ok')}</div>` : ''}<div class="kpis">
      ${kpiN('Patients registered', d.patients)}${kpiN('Admitted now', d.admitted_now, 'int', 'info')}
      ${kpiN('Bed occupancy', d.bed_occupancy_pct, 'pct', d.bed_occupancy_pct > 85 ? 'crit' : d.bed_occupancy_pct > 70 ? 'warn' : 'ok')}
      ${kpiN('Waiting in OPD', qs ? qs.waiting : 0, 'int', qs && qs.waiting > 10 ? 'warn' : '')}${kpiN('Average OPD wait', qs ? qs.avg_wait_min : 0, 'min')}
      ${kpiN('Collected', d.revenue_collected, 'money', 'ok')}${kpiN('Outstanding balance', d.outstanding_balance, 'money', d.outstanding_balance ? 'warn' : '')}
      ${kpiN('Insurance claims pending', d.claims_pending)}${kpiN('Low-stock medicines', d.low_stock_medicines, 'int', d.low_stock_medicines ? 'warn' : 'ok')}
      ${kpiN('Medicines expiring in 60 days', d.expiring_medicines, 'int', d.expiring_medicines ? 'warn' : 'ok')}${kpiN('Lab tests waiting', d.pending_lab_orders)}</div>
      <div class="cols" style="grid-template-columns:1fr 1fr">${panel('Appointments, last 14 days', html`<div class="pad">${bars(ov.labels, ov.appointments)}</div>`)}
      ${panel('Payments collected, last 14 days', html`<div class="pad">${bars(ov.labels, ov.revenue, money)}</div>`)}</div>${feedPanel()}`;
  } else if (role === 'doctor' || role === 'nurse') {
    const [wl, q, notes] = await Promise.all([safe(api('/clinical/watchlist')), safe(api('/queue')), safe(api('/notifications?unread=true&limit=5'))]);
    body = html`${(wl || []).length ? html`<div class="wall">${wl.slice(0, 4).map(w => html`<a class="wall-item" href="#/patients/${w.patient_id}" data-key="w${w.patient_id}-${w.news2}">${monitor(w, w.name, true)}</a>`)}</div>` : ''}
      <div class="cols"><div>${panel('Deterioration watchlist', watchTable(wl || []))}${panel('Waiting in OPD', miniQueue(q || []), html`<a href="#/queue">Open queue</a>`)}</div>
      <div>${panel('Unread alerts', (notes || []).length ? html`${notes.map(n => html`<div class="note unread"><span></span><div><h3>${n.title}</h3><p>${n.body}</p></div><span>${badge(n.level, n.level === 'critical' ? 'crit' : n.level === 'warning' ? 'warn' : 'info')}</span></div>`)}` : empty('No unread alerts.'), html`<a href="#/notifications">All alerts</a>`)}${feedPanel()}</div></div>`;
  } else if (role === 'receptionist') {
    const [qs, q] = await Promise.all([safe(api('/queue/stats')), safe(api('/queue'))]);
    actions = html`${formBtn('Register patient', 'patient', {}, 'primary')}${formBtn('Add walk-in', 'queue')}${formBtn('Book appointment', 'appointment')}${formBtn('New invoice', 'invoice')}`;
    body = html`<div class="kpis">${kpi('Waiting now', qs ? qs.waiting : '–')}${kpi('Average wait', qs ? qs.avg_wait_min + ' min' : '–')}${kpi('Seen today', qs ? qs.seen_today : '–', 'ok')}</div>
      ${panel('Waiting in OPD', miniQueue(q || []), html`<a href="#/queue">Open queue</a>`)}${feedPanel()}`;
  } else if (role === 'pharmacist') {
    const [rx, low, exp, pm] = await Promise.all([api('/pharmacy/prescriptions'), api('/pharmacy/medicines?low_stock=true'), api('/pharmacy/expiring'), patientMap()]);
    const meds = Object.fromEntries((await api('/pharmacy/medicines')).map(m => [m.id, m]));
    body = html`<div class="kpis">${kpi('Prescriptions to dispense', rx.length, rx.length ? 'info' : 'ok')}${kpi('Low stock', low.length, low.length ? 'warn' : 'ok')}${kpi('Expired or expiring soon', exp.length, exp.length ? 'warn' : 'ok')}</div>
      ${panel('To dispense', rx.length ? table(['Patient', 'Medicine', 'Dosage', 'Qty'], rx.slice(0, 8).map(r => [pm[r.patient_id]?.full_name, meds[r.medicine_id]?.name, r.dosage, r.quantity])) : empty('Nothing waiting to be dispensed.'), html`<a href="#/pharmacy">Open pharmacy</a>`)}${feedPanel()}`;
  } else {
    const o = await api('/lab/orders?status=ordered'), pm = await patientMap();
    body = html`<div class="kpis">${kpi('Tests waiting for results', o.length, o.length ? 'info' : 'ok')}</div>
      ${panel('Waiting for results', o.length ? table(['Patient', 'Test'], o.slice(0, 10).map(x => [pm[x.patient_id]?.full_name, x.test_name])) : empty('No tests waiting.'), html`<a href="#/lab">Open laboratory</a>`)}${feedPanel()}`;
  }
  return { title: `Hello, ${first}`, actions, body, refresh: 60000 };
};

// ---------------------------------------------------------------- OPD queue
function tokenTile(e, serving) {
  const acts = e.status === 'waiting'
    ? html`${btn('Call in', 'queue-status', { id: e.id, status: 'in_consultation' }, 'sm primary')}${btn('Left', 'queue-status', { id: e.id, status: 'left' }, 'sm ghost')}`
    : html`${btn('Done', 'queue-status', { id: e.id, status: 'done' }, 'sm primary')}`;
  return html`<article class="token p${e.priority} ${serving ? 'serving' : ''}" data-key="q${e.id}-${e.status}-${e.priority}">
    <div class="tk">${e.token}</div>
    <div class="who"><strong>${serving ? e.patient_name : patientLink(e.patient_id, e.patient_name)}</strong><span>${e.complaint || 'No complaint noted'} · ${e.age}y · ${e.department}</span></div>
    <div class="meta">${PRI[e.priority]}<br>${serving ? 'With clinician' : 'Waiting'} <b class="clock mono" data-since="${serving ? e.called_at : e.created_at}">--:--</b></div>
    <div class="row row-actions">${can(['doctor', 'nurse', 'receptionist']) ? acts : ''}</div></article>`;
}
PAGES.queue = async () => {
  const dept = UI.qdept;
  const [rows, st, docs] = await Promise.all([api('/queue' + (dept ? '?department=' + encodeURIComponent(dept) : '')), api('/queue/stats'), api('/doctors')]);
  const depts = [...new Set([...docs.map(d => d.department), 'Emergency'])].sort();
  const serving = rows.filter(r => r.status === 'in_consultation'), waiting = rows.filter(r => r.status === 'waiting');
  return {
    title: 'OPD queue', refresh: 60000,
    actions: html`<select data-change="qdept" aria-label="Department" style="width:auto"><option value="">All departments</option>${depts.map(d => html`<option ${raw(d === dept ? 'selected' : '')}>${d}</option>`)}</select>${formBtn('Add walk-in', 'queue', {}, 'primary')}`,
    body: html`<div class="board-head"><div><b>${st.waiting}</b><span>waiting</span></div><div><b>${st.avg_wait_min}</b><span>average wait (min)</span></div><div><b>${st.seen_today}</b><span>seen today</span></div></div>
      <h2 class="section-label">Now with a clinician</h2>
      <div class="tokens">${serving.length ? serving.map(e => tokenTile(e, true)) : empty('No one is in consultation. Call the next patient from the list below.')}</div>
      <h2 class="section-label">Waiting, most urgent first</h2>
      <div class="tokens">${waiting.length ? waiting.map(e => tokenTile(e, false)) : empty('No one is waiting. Add a walk-in to issue a token.')}</div>`,
  };
};

// ---------------------------------------------------------------- appointments
PAGES.appointments = async () => {
  const doc = UI.apptDoctor;
  const [ap, pm, docs] = await Promise.all([api('/appointments' + (doc ? '?doctor_id=' + doc : '')), patientMap(), api('/doctors')]);
  const dm = Object.fromEntries(docs.map(d => [d.id, d]));
  const act = a => a.status === 'scheduled' ? html`${btn('Check in', 'appt-status', { id: a.id, status: 'checked_in' }, 'sm primary')}${btn('No-show', 'appt-status', { id: a.id, status: 'no_show' }, 'sm ghost')}${btn('Cancel', 'appt-status', { id: a.id, status: 'cancelled' }, 'sm ghost')}`
    : a.status === 'checked_in' ? btn('Complete', 'appt-status', { id: a.id, status: 'completed' }, 'sm primary') : '';
  const tone = { scheduled: 'info', checked_in: 'warn', completed: 'ok', cancelled: '', no_show: 'crit' };
  return {
    title: 'Appointments',
    actions: html`<select data-change="apptDoctor" aria-label="Doctor" style="width:auto"><option value="">All doctors</option>${docs.map(d => html`<option value="${d.id}" ${raw(String(d.id) === String(doc) ? 'selected' : '')}>${d.full_name}</option>`)}</select>${formBtn('Book appointment', 'appointment', {}, 'primary')}`,
    body: panel('Schedule', ap.length ? table(['When', 'Patient', 'Doctor', 'Reason', 'Status', ''], ap.map(a => [fmtLocal(a.scheduled_at), pm[a.patient_id] ? patientLink(a.patient_id, pm[a.patient_id].full_name) : '#' + a.patient_id, dm[a.doctor_id]?.full_name || '–', a.reason || '–', badge(a.status.replace('_', ' '), tone[a.status]), html`<div class="row">${act(a)}</div>`])) : empty('No appointments yet. Book one for a registered patient.')),
  };
};

// ---------------------------------------------------------------- wards
PAGES.wards = async () => {
  const [wards, disc, pm] = await Promise.all([api('/wards'), api('/admissions?status=discharged'), patientMap()]);
  const isAdmin = S.user.role === 'admin';
  const bedHtml = (b, kind) => html`<div class="bed ${b.status} ${kind}" data-key="b${b.id}-${b.status}-${b.patient_id || 0}"><span class="lbl">${b.label}${b.status === 'occupied' && kind === 'icu' ? html` <span class="beat" style="animation-duration:.85s">♥</span>` : ''}</span>
    ${b.status === 'occupied' ? html`<strong>${patientLink(b.patient_id, b.patient_name)}</strong><small>since ${fmtDT(b.admitted_at)}</small>` : html`<small>${b.status === 'cleaning' ? 'Needs cleaning' : 'Free'}</small>`}
    <div class="row">${b.status === 'available' ? formBtn('Admit', 'admit', { bed_id: b.id }, 'sm') : ''}
    ${b.status === 'occupied' && can(['doctor']) ? formBtn('Discharge', 'discharge', { id: b.admission_id }, 'sm') : ''}
    ${b.status === 'cleaning' && can(['nurse']) ? btn('Mark clean', 'bed-status', { id: b.id, status: 'available' }, 'sm primary') : ''}</div></div>`;
  return {
    title: 'Wards and beds',
    actions: html`${formBtn('Admit patient', 'admit', {}, 'primary')}${isAdmin ? formBtn('Add ward', 'ward') : ''}`,
    body: html`${wards.length ? wards.map(w => panel(`${w.name}`, html`<div class="beds">${w.beds.length ? w.beds.map(b => bedHtml(b, w.kind)) : empty('No beds in this ward yet.')}</div>`,
      html`<div class="row">${badge(`${w.available} of ${w.beds.length} free`, w.available ? 'ok' : 'crit')}${badge(w.kind)}${isAdmin ? formBtn('Add bed', 'bed', { id: w.id, name: w.name }, 'sm') : ''}</div>`)) : panel('Wards', empty('No wards yet. An administrator can add wards and beds.'))}
      ${disc.length ? panel('Recently discharged', table(['Patient', 'Diagnosis', 'Discharged', ''], disc.slice(0, 8).map(a => [pm[a.patient_id] ? patientLink(a.patient_id, pm[a.patient_id].full_name) : '#' + a.patient_id, a.diagnosis || '–', fmtDT(a.discharged_at), btn('View summary', 'view-summary', { id: a.id }, 'sm')]))) : ''}`,
  };
};

// ---------------------------------------------------------------- pharmacy
PAGES.pharmacy = async () => {
  const tab = curTab('pharm', can(['pharmacist']) ? 'dispense' : 'stock'), isPh = can(['pharmacist']);
  const meds = await api('/pharmacy/medicines');
  let inner;
  if (tab === 'stock') {
    inner = panel('Stock', table(['Medicine', 'In stock', 'Reorder at', 'Price', 'Batch', 'Expiry', ''], meds.map(m => [m.name,
      m.stock <= m.reorder_level ? badge(`${m.stock} low`, 'warn') : m.stock, m.reorder_level, money(m.unit_price), m.batch_no || '–', expiryBadge(m.expiry_date),
      isPh ? formBtn('Restock', 'restock', { id: m.id, name: m.name }, 'sm') : '']), [2, 3]));
  } else if (tab === 'dispense') {
    const [rx, pm] = await Promise.all([api('/pharmacy/prescriptions'), patientMap()]), mm = Object.fromEntries(meds.map(m => [m.id, m]));
    inner = panel('Prescriptions waiting', rx.length ? table(['Patient', 'Medicine', 'Dosage', 'Qty', 'Stock', ''], rx.map(r => [pm[r.patient_id] ? patientLink(r.patient_id, pm[r.patient_id].full_name) : '#' + r.patient_id,
      mm[r.medicine_id]?.name, r.dosage, r.quantity, mm[r.medicine_id]?.stock, isPh ? btn('Dispense', 'dispense', { id: r.id }, 'sm primary') : ''])) : empty('Nothing is waiting to be dispensed.'));
  } else {
    const exp = await api('/pharmacy/expiring');
    inner = panel('Expired or expiring within 60 days', exp.length ? table(['Medicine', 'Batch', 'In stock', 'Expiry'], exp.map(m => [m.name, m.batch_no || '–', m.stock, expiryBadge(m.expiry_date)])) : empty('No medicines are close to expiry.'));
  }
  return { title: 'Pharmacy', actions: isPh ? formBtn('Add medicine', 'medicine', {}, 'primary') : '',
    body: html`${tabs('pharm', [{ v: 'dispense', t: 'To dispense' }, { v: 'stock', t: 'Stock' }, { v: 'expiry', t: 'Expiry' }], isPh ? 'dispense' : 'stock')}${inner}` };
};

// ---------------------------------------------------------------- laboratory
PAGES.lab = async () => {
  const tab = curTab('lab', 'ordered');
  const [orders, pm] = await Promise.all([api('/lab/orders?status=' + tab), patientMap()]);
  const rows = orders.map(o => [pm[o.patient_id] ? patientLink(o.patient_id, pm[o.patient_id].full_name) : '#' + o.patient_id, o.test_name,
    o.status === 'completed' ? html`<b class="mono">${o.result_value} ${o.unit}</b> ${badge(o.flag, flagTone(o.flag))} <span class="muted">range ${o.ref_low} to ${o.ref_high}</span>` : badge('Awaiting result', 'info'),
    o.status === 'ordered' && can(['lab_tech']) ? formBtn('Enter result', 'labResult', { id: o.id, test: o.test_name }, 'sm primary') : '']);
  return { title: 'Laboratory', body: html`${tabs('lab', [{ v: 'ordered', t: 'Waiting for results' }, { v: 'completed', t: 'Completed' }], 'ordered')}
    ${panel(tab === 'ordered' ? 'Waiting for results' : 'Completed tests', rows.length ? table(['Patient', 'Test', 'Result', ''], rows) : empty(tab === 'ordered' ? 'No tests are waiting. Doctors order tests from the patient page.' : 'No completed tests yet.'))}` };
};

// ---------------------------------------------------------------- billing
PAGES.billing = async () => {
  const st = UI.billStatus;
  const [all, pm] = await Promise.all([api('/billing/invoices'), patientMap()]);
  const list = st ? all.filter(i => i.status === st) : all;
  const open = all.filter(i => i.status !== 'paid');
  const claimBadge = i => i.claim_status === 'none' ? '–' : html`${badge(i.claim_status, { submitted: 'warn', approved: 'ok', rejected: 'crit' }[i.claim_status])} <span class="muted">${i.insurance_provider} ${money(i.insurance_claim)}</span>`;
  const acts = i => html`<div class="row">${i.balance_due > 0 ? formBtn('Pay', 'payment', { id: i.id, balance: i.balance_due }, 'sm primary') : ''}
    ${i.balance_due > 0 && ['none', 'rejected'].includes(i.claim_status) ? formBtn('Claim', 'claim', { id: i.id, balance: i.balance_due }, 'sm') : ''}
    ${i.claim_status === 'submitted' ? html`${btn('Approve claim', 'claim-decision', { id: i.id, ok: 1 }, 'sm')}${btn('Reject', 'claim-decision', { id: i.id, ok: 0 }, 'sm ghost')}` : ''}</div>`;
  return {
    title: 'Billing',
    actions: html`<select data-change="billStatus" aria-label="Status" style="width:auto"><option value="">All invoices</option>${['unpaid', 'partial', 'paid'].map(s => html`<option value="${s}" ${raw(s === st ? 'selected' : '')}>${s[0].toUpperCase() + s.slice(1)}</option>`)}</select>${btn('Export CSV', 'export-csv')}${formBtn('New invoice', 'invoice', {}, 'primary')}`,
    body: html`<div class="kpis">${kpi('Open invoices', open.length)}${kpi('Outstanding', money(open.reduce((s, i) => s + i.balance_due, 0)), open.length ? 'warn' : 'ok')}${kpi('Collected', money(all.reduce((s, i) => s + i.amount_paid, 0)), 'ok')}${kpi('Claims awaiting insurer', all.filter(i => i.claim_status === 'submitted').length)}</div>
      ${panel('Invoices', list.length ? table(['#', 'Patient', 'Date', 'Total', 'Paid', 'Balance', 'Status', 'Insurance', ''], list.map(i => [i.id, pm[i.patient_id] ? patientLink(i.patient_id, pm[i.patient_id].full_name) : '#' + i.patient_id, fmtDT(i.created_at), money(i.total), money(i.amount_paid), money(i.balance_due), badge(i.status, { paid: 'ok', partial: 'warn', unpaid: 'crit' }[i.status]), claimBadge(i), acts(i)]), [3, 4, 5]) : empty(all.length ? 'No invoices with that status.' : 'No invoices yet. Create one from here or from a patient page.'))}`,
  };
};

// ---------------------------------------------------------------- alerts
PAGES.notifications = async () => {
  const n = await api('/notifications?limit=100');
  return { title: 'Alerts', actions: n.some(x => !x.is_read) ? btn('Mark all as read', 'read-all') : '',
    body: panel('Latest', n.length ? html`${n.map(x => html`<div class="note ${x.is_read ? '' : 'unread'}" data-key="n${x.id}"><span>${badge(x.level, x.level === 'critical' ? 'crit' : x.level === 'warning' ? 'warn' : 'info')}</span>
      <div><h3>${x.link ? html`<a href="${x.link}">${x.title}</a>` : x.title}</h3><p>${x.body}</p><p>${fmtDT(x.created_at)}</p></div>${x.is_read ? '' : btn('Mark read', 'read-note', { id: x.id }, 'sm ghost')}</div>`)}` : empty('No alerts. Critical lab results, urgent walk-ins, low stock and high-risk vitals will appear here.')) };
};

// ---------------------------------------------------------------- administration
PAGES.admin = async () => {
  const tab = curTab('admin', 'users');
  let inner, actions = '';
  if (tab === 'users') {
    const us = await api('/admin/users'); actions = formBtn('Add staff account', 'user', {}, 'primary');
    inner = panel('Staff accounts', table(['Name', 'Email', 'Role', 'Position', 'Reports to', 'Status', ''], us.map(u => [u.full_name, u.email, ROLE_LABEL[u.role], u.position || '–', (us.find(m => m.id === u.manager_id) || {}).full_name || '–', u.is_active ? badge('Active', 'ok') : badge('Disabled'),
      u.id === S.user.id ? formBtn('Position', 'staffEdit', { id: u.id, name: u.full_name, position: u.position || '', department: u.department || '', manager_id: u.manager_id || '' }, 'sm') : html`<div class="row">${formBtn('Position', 'staffEdit', { id: u.id, name: u.full_name, position: u.position || '', department: u.department || '', manager_id: u.manager_id || '' }, 'sm')}${btn(u.is_active ? 'Disable' : 'Enable', 'user-update', { id: u.id, active: u.is_active ? 0 : 1 }, 'sm ghost')}${btn('Unlock', 'user-update', { id: u.id, unlock: 1 }, 'sm ghost')}</div>`])));
  } else if (tab === 'doctors') {
    const ds = await api('/doctors'); actions = formBtn('Add doctor', 'doctor', {}, 'primary');
    inner = panel('Doctors', ds.length ? table(['Name', 'Specialization', 'Department'], ds.map(d => [d.full_name, d.specialization, d.department])) : empty('No doctors yet. Add one so appointments can be booked.'));
  } else {
    const log = await api('/admin/audit?limit=150');
    inner = panel('Audit trail, newest first', table(['When', 'Who', 'Action', 'Detail'], log.map(l => [fmtDT(l.at), l.user, html`<span class="mono">${l.action}</span>`, l.detail])));
  }
  return { title: 'Administration', actions, body: html`${tabs('admin', [{ v: 'users', t: 'Staff' }, { v: 'doctors', t: 'Doctors' }, { v: 'audit', t: 'Audit trail' }], 'users')}${inner}` };
};
