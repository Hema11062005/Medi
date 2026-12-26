'use strict';
/* MediSync web app. Vanilla JS, no build step.
   app.js   : helpers, API client, forms, router, sign-in
   pages.js : one function per screen */

// ---------- safe HTML templating: interpolated values are escaped unless wrapped in raw()
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
class Raw { constructor(s) { this.s = s; } }
const raw = s => new Raw(s);
const val = v => v instanceof Raw ? v.s : Array.isArray(v) ? v.map(val).join('') : (v === false || v == null) ? '' : esc(v);
const html = (strs, ...vals) => new Raw(strs.reduce((a, s, i) => a + s + (i < vals.length ? val(vals[i]) : ''), ''));

// ---------- formatting
const utc = s => new Date(/[zZ]$|[+-]\d\d:?\d\d$/.test(s) ? s : s + 'Z');
const fmtDT = s => s ? utc(s).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) : '–';
const fmtLocal = s => s ? new Date(s).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) : '–';
const fmtDate = s => s ? new Date(s + 'T00:00').toLocaleDateString([], { dateStyle: 'medium' }) : '–';
const money = n => '₹' + Number(n || 0).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const ageOf = dob => { const d = new Date(dob), t = new Date(); let a = t.getFullYear() - d.getFullYear(); if (t < new Date(t.getFullYear(), d.getMonth(), d.getDate())) a--; return a; };
const PRI = { 1: 'Resuscitation', 2: 'Emergent', 3: 'Urgent', 4: 'Less urgent', 5: 'Non-urgent' };
const ROLE_LABEL = { admin: 'Administrator', ceo: 'CEO', doctor: 'Doctor', nurse: 'Nurse', receptionist: 'Front desk', pharmacist: 'Pharmacist', lab_tech: 'Lab technician' };

// ---------- state
const S = { token: localStorage.getItem('ms_token'), user: null };
const UI = { q: '', qdept: '', apptDoctor: '', billStatus: '', wfPos: '', wfDept: '', wfRole: '', wfQ: '', tabs: {} };
let navId = 0, timer = null, bellTimer = null, currentForm = null, pendingRx = null;

// ---------- API client
class ApiError extends Error { constructor(msg, status, detail) { super(msg); this.status = status; this.detail = detail; } }
function detailText(d) {
  if (typeof d === 'string') return d;
  if (Array.isArray(d)) return d.map(e => `${(e.loc || []).slice(1).join('.') || 'field'}: ${e.msg}`).join('; ');
  if (d && d.message) return d.message;
  return 'Something went wrong. Try again.';
}
async function api(path, { method = 'GET', json, form } = {}) {
  const headers = {};
  if (S.token) headers.Authorization = 'Bearer ' + S.token;
  let body;
  if (json !== undefined) { headers['Content-Type'] = 'application/json'; body = JSON.stringify(json); }
  if (form) body = new URLSearchParams(form);
  let r;
  try { r = await fetch(path, { method, headers, body }); }
  catch { throw new ApiError('Cannot reach the server. Check that it is running.', 0); }
  if (r.status === 401 && S.token && !path.startsWith('/auth/login')) { logout(); throw new ApiError('Your session expired. Sign in again.', 401); }
  if (!r.ok) {
    let d; try { d = (await r.json()).detail; } catch { /* no body */ }
    throw new ApiError(detailText(d), r.status, d);
  }
  return (r.headers.get('content-type') || '').includes('json') ? r.json() : r.text();
}
const safe = p => p.catch(() => null);

// ---------- UI primitives
function toast(msg, tone = 'ok') {
  const t = document.createElement('div');
  t.className = 'toast ' + (tone === 'ok' ? '' : tone); t.textContent = msg;
  $('#toasts').append(t); setTimeout(() => t.remove(), 5000);
}
function openModal(title, body, wide = false) {
  closeModal();
  const m = document.createElement('div'); m.className = 'modal-back';
  m.innerHTML = html`<div class="modal ${wide ? 'wide' : ''}" role="dialog" aria-modal="true" aria-label="${title}">
    <header><h2>${title}</h2><button class="icon-btn" data-act="close-modal" aria-label="Close">×</button></header>
    <div class="modal-body">${body}</div></div>`.s;
  document.body.append(m);
  const first = $('input:not([type=hidden]),select,textarea', m); if (first) first.focus();
}
const closeModal = () => { $('.modal-back')?.remove(); if (LIVE.pending) { LIVE.pending = false; scheduleRefresh(); } };
const badge = (t, tone = '') => html`<span class="badge ${tone}">${t}</span>`;
const empty = msg => html`<div class="empty">${msg}</div>`;
const panel = (title, body, action = '') => html`<section class="panel"><header><h2>${title}</h2>${action}</header>${body}</section>`;
const table = (heads, rows, numCols = []) => !rows.length ? '' : html`<div class="table-wrap"><table>
  <thead><tr>${heads.map((h, i) => html`<th class="${numCols.includes(i) ? 'num' : ''}">${h}</th>`)}</tr></thead>
  <tbody>${rows.map(r => html`<tr>${r.map((c, i) => html`<td class="${numCols.includes(i) ? 'num' : ''}">${c}</td>`)}</tr>`)}</tbody></table></div>`;
const REDUCED = matchMedia('(prefers-reduced-motion: reduce)').matches;
const FMT = { int: n => Math.round(n).toLocaleString('en-IN'), money, pct: n => (Math.round(n * 10) / 10) + '%', min: n => (Math.round(n * 10) / 10) + ' min' };
const kpiN = (label, n, fmt = 'int', tone = '') => html`<div class="kpi ${tone}"><b data-num="${n}" data-fmt="${fmt}" data-label="${label}">${FMT[fmt](n)}</b><span>${label}</span></div>`;
const LASTNUM = {};
function animateCounters(root) {
  $$('[data-num]', root).forEach(el => {
    const to = Number(el.dataset.num), key = el.dataset.label, from = LASTNUM[key] ?? 0, f = FMT[el.dataset.fmt];
    LASTNUM[key] = to;
    if (REDUCED || from === to) return;
    const t0 = performance.now();
    const step = now => { const k = Math.min(1, (now - t0) / 700), e = 1 - Math.pow(1 - k, 3); el.textContent = f(from + (to - from) * e); if (k < 1 && el.isConnected) requestAnimationFrame(step); else el.textContent = f(to); };
    requestAnimationFrame(step);
  });
}
const kpi = (label, value, tone = '') => html`<div class="kpi ${tone}"><b>${value}</b><span>${label}</span></div>`;
const btn = (label, act, data = {}, cls = '') => html`<button class="btn ${cls}" data-act="${act}" ${raw(Object.entries(data).map(([k, v]) => `data-${k}="${esc(v)}"`).join(' '))}>${label}</button>`;
const formBtn = (label, form, ctx = {}, cls = '') => btn(label, 'form', { form, ctx: JSON.stringify(ctx) }, cls);
const patientLink = (id, name) => html`<a href="#/patients/${id}">${name}</a>`;
const riskTone = r => ({ low: 'ok', medium: 'warn', high: 'crit' }[r] || '');
const flagTone = f => ({ normal: 'ok', low: 'warn', high: 'warn', critical: 'crit' }[f] || '');

function bars(labels, values, fmt = v => v) {
  const W = 560, H = 150, P = 8, max = Math.max(...values, 1), bw = (W - P * 2) / values.length;
  const day = l => new Date(l + 'T00:00').toLocaleDateString([], { day: 'numeric', month: 'short' });
  const ticks = [0, Math.floor(values.length / 2), values.length - 1];
  return raw(`<svg class="chart" viewBox="0 0 ${W} ${H + 22}" role="img" aria-label="Bar chart over ${values.length} days">`
    + values.map((v, i) => { const h = Math.round(v / max * H); return `<rect x="${P + i * bw + 2}" y="${H - h + 4}" width="${Math.max(bw - 4, 1)}" height="${Math.max(h, 1)}" rx="2" fill="var(--primary)" opacity="${v ? 1 : 0.25}"><title>${esc(day(labels[i]))}: ${esc(fmt(v))}</title></rect>`; }).join('')
    + ticks.map(i => `<text x="${P + i * bw + bw / 2}" y="${H + 20}" text-anchor="${i === 0 ? 'start' : i === values.length - 1 ? 'end' : 'middle'}">${esc(day(labels[i]))}</text>`).join('')
    + '</svg>');
}

// ---------- forms: declarative specs, one generic renderer
function fieldHtml(f) {
  const id = 'f_' + f.name, req = f.required ? 'required' : '';
  const cls = `field ${f.full ? 'full' : ''} ${f.span ? 'w' + f.span : ''}`;
  if (f.type === 'checkbox') return html`<div class="field full"><label class="check"><input type="checkbox" name="${f.name}" ${raw(f.value ? 'checked' : '')}> ${f.label}</label></div>`;
  const lab = html`<label for="${id}">${f.label}${f.required ? raw('<span class="req"> *</span>') : ''}</label>`;
  let input;
  if (f.type === 'select') input = html`<select id="${id}" name="${f.name}" ${raw(req)}>${f.options.map(o => html`<option value="${o.v}" ${raw(String(o.v) === String(f.value ?? '') ? 'selected' : '')}>${o.t}</option>`)}</select>`;
  else if (f.type === 'textarea') input = html`<textarea id="${id}" name="${f.name}" rows="3" ${raw(req)}>${f.value ?? ''}</textarea>`;
  else input = html`<input id="${id}" name="${f.name}" type="${f.type || 'text'}" value="${f.value ?? ''}" placeholder="${f.placeholder ?? ''}" autocomplete="${f.type === 'password' ? 'new-password' : 'off'}"
      ${raw((f.step ? `step="${f.step}" ` : '') + (f.min != null ? `min="${f.min}" ` : '') + (f.max != null ? `max="${f.max}" ` : '') + (f.datalist ? `list="dl_${f.name}" ` : '') + req)}>
      ${f.datalist ? html`<datalist id="dl_${f.name}">${f.datalist.map(x => html`<option value="${x}">`)}</datalist>` : ''}`;
  return html`<div class="${cls}">${lab}${input}${f.hint ? html`<small>${f.hint}</small>` : ''}</div>`;
}
function readForm(form) {
  const o = {};
  for (const el of form.elements) {
    if (!el.name) continue;
    if (el.type === 'checkbox') o[el.name] = el.checked;
    else if (el.value !== '') o[el.name] = (el.type === 'number' || (el.tagName === 'SELECT' && /_id$/.test(el.name))) ? Number(el.value) : el.value;
  }
  return o;
}
const done = msg => { closeModal(); toast(msg); route(); };

const opt = (v, t) => ({ v, t });
const patientOpts = async () => (await api('/patients?limit=200')).map(p => opt(p.id, `${p.full_name} (${p.mrn})`));
const doctorOpts = async () => (await api('/doctors')).map(d => opt(d.id, `${d.full_name}, ${d.specialization}`));
const GENDERS = ['Female', 'Male', 'Other'].map(g => opt(g, g));
const BLOOD = [opt('', 'Not recorded'), ...['A+', 'A-', 'B+', 'B-', 'AB+', 'AB-', 'O+', 'O-'].map(b => opt(b, b))];
const METHODS = ['cash', 'card', 'upi', 'bank'].map(m => opt(m, m.toUpperCase() === 'UPI' ? 'UPI' : m[0].toUpperCase() + m.slice(1)));

const FORMS = {
  patient: {
    title: 'Register patient', submit: 'Register patient',
    fields: () => [
      { name: 'full_name', label: 'Full name', required: true, full: true },
      { name: 'date_of_birth', label: 'Date of birth', type: 'date', required: true },
      { name: 'gender', label: 'Gender', type: 'select', options: GENDERS, required: true },
      { name: 'phone', label: 'Phone', type: 'tel' }, { name: 'blood_group', label: 'Blood group', type: 'select', options: BLOOD },
      { name: 'allergies', label: 'Allergies', full: true, placeholder: 'penicillin, sulfa', hint: 'Separate with commas. Prescriptions are checked against this list.' },
      { name: 'emergency_contact', label: 'Emergency contact', full: true, placeholder: 'Name and phone' }],
    run: async v => { const p = await api('/patients', { method: 'POST', json: v }); closeModal(); toast(`Registered ${p.full_name} (${p.mrn})`); location.hash = '#/patients/' + p.id; },
  },
  vitals: {
    title: 'Record vitals', submit: 'Save vitals',
    fields: () => [
      { name: 'heart_rate', label: 'Heart rate (bpm)', type: 'number', required: true, span: 2, min: 0, max: 300 },
      { name: 'systolic_bp', label: 'Systolic BP', type: 'number', required: true, span: 2, min: 0, max: 300 },
      { name: 'diastolic_bp', label: 'Diastolic BP', type: 'number', required: true, span: 2, min: 0, max: 200 },
      { name: 'resp_rate', label: 'Breaths / min', type: 'number', required: true, span: 2, min: 0, max: 80 },
      { name: 'spo2', label: 'SpO₂ (%)', type: 'number', required: true, span: 2, min: 0, max: 100 },
      { name: 'temperature_c', label: 'Temp (°C)', type: 'number', step: '0.1', required: true, span: 2, min: 25, max: 45 },
      { name: 'on_oxygen', label: 'Patient is on supplemental oxygen', type: 'checkbox' },
      { name: 'alert', label: 'Patient is alert and responsive', type: 'checkbox', value: true }],
    run: async (v, c) => {
      const r = await api(`/patients/${c.patient_id}/vitals`, { method: 'POST', json: v });
      closeModal(); toast(`NEWS2 score ${r.news2_score}: ${r.risk_level} risk`, r.risk_level === 'low' ? 'ok' : r.risk_level === 'medium' ? 'warn' : 'bad'); route();
    },
  },
  prescribe: {
    title: 'Prescribe medicine', submit: 'Prescribe',
    fields: async () => [
      { name: 'doctor_id', label: 'Prescribing doctor', type: 'select', options: await doctorOpts(), required: true, full: true },
      { name: 'medicine_id', label: 'Medicine', type: 'select', required: true, full: true, options: (await api('/pharmacy/medicines')).map(m => opt(m.id, `${m.name} (${m.stock} in stock)`)) },
      { name: 'dosage', label: 'Dosage', required: true, placeholder: '500 mg, three times a day for 5 days' },
      { name: 'quantity', label: 'Quantity', type: 'number', min: 1, required: true }],
    run: async (v, c) => {
      const body = { ...v, patient_id: c.patient_id };
      try { await api('/pharmacy/prescriptions', { method: 'POST', json: body }); done('Prescription saved'); }
      catch (e) {
        if (e.status === 409 && e.detail && e.detail.warnings) {
          pendingRx = body;
          openModal('Safety warning', html`<ul class="warnlist">${e.detail.warnings.map(w => html`<li>${w}</li>`)}</ul>
            <p class="muted">Review these before continuing. Overriding is recorded in the audit log.</p>
            <div class="actions">${btn('Cancel prescription', 'close-modal', {}, 'ghost')}${btn('Prescribe anyway', 'force-rx', {}, 'danger')}</div>`);
          return;
        }
        throw e;
      }
    },
  },
  labOrder: {
    title: 'Order lab test', submit: 'Order test',
    fields: async () => [
      { name: 'doctor_id', label: 'Ordering doctor', type: 'select', options: await doctorOpts(), required: true, full: true },
      { name: 'test_name', label: 'Test', required: true, full: true, datalist: ['Complete blood count', 'Blood glucose (fasting)', 'HbA1c', 'Troponin I', 'Serum creatinine', 'Lipid profile', 'Liver function test', 'Urine routine', 'CRP'] }],
    run: async (v, c) => { await api('/lab/orders', { method: 'POST', json: { ...v, patient_id: c.patient_id } }); done('Lab test ordered'); },
  },
  labResult: {
    title: c => `Enter result: ${c.test}`, submit: 'Save result',
    fields: () => [
      { name: 'result_value', label: 'Result', type: 'number', step: 'any', required: true, span: 2 },
      { name: 'unit', label: 'Unit', required: true, span: 2, placeholder: 'mg/dL' },
      { name: 'ref_low', label: 'Normal range, low', type: 'number', step: 'any', required: true, span: 3 },
      { name: 'ref_high', label: 'Normal range, high', type: 'number', step: 'any', required: true, span: 3 }],
    run: async (v, c) => { const r = await api(`/lab/orders/${c.id}/result`, { method: 'POST', json: v }); closeModal(); toast(`Saved. Flagged ${r.flag}.${r.flag === 'critical' ? ' Doctors have been alerted.' : ''}`, r.flag === 'critical' ? 'warn' : 'ok'); route(); },
  },
  appointment: {
    title: 'Book appointment', submit: 'Book appointment',
    fields: async c => [
      { name: 'patient_id', label: 'Patient', type: 'select', options: await patientOpts(), value: c.patient_id, required: true, full: true },
      { name: 'doctor_id', label: 'Doctor', type: 'select', options: await doctorOpts(), required: true, full: true },
      { name: 'day', label: 'Day', type: 'date', span: 3, hint: 'Pick a day to see free slots.' },
      { name: 'scheduled_at', label: 'Date and time', type: 'datetime-local', required: true, span: 3 },
      { name: 'duration_min', label: 'Minutes', type: 'number', value: 30, min: 5, max: 240, span: 2 },
      { name: 'reason', label: 'Reason for visit', span: 4 }],
    extra: () => html`<div class="row" style="margin-top:.6rem">${btn('Show free slots', 'find-slots', {}, 'sm')}</div><div class="slots" id="slots"></div>`,
    run: async v => { delete v.day; await api('/appointments', { method: 'POST', json: v }); done('Appointment booked'); },
  },
  queue: {
    title: 'Add walk-in to queue', submit: 'Add to queue',
    fields: async c => {
      const depts = [...new Set([...(await api('/doctors')).map(d => d.department), 'Emergency'])].sort();
      return [
        { name: 'patient_id', label: 'Patient', type: 'select', options: await patientOpts(), value: c.patient_id, required: true, full: true },
        { name: 'department', label: 'Department', type: 'select', options: depts.map(d => opt(d, d)), required: true, full: true },
        { name: 'complaint', label: 'Main complaint', full: true, placeholder: 'chest pain, fever for 3 days, sprained ankle…', hint: 'Used to suggest urgency when no priority is chosen.' },
        { name: 'priority', label: 'Priority', type: 'select', full: true, options: [opt('', 'Suggest from complaint'), ...[1, 2, 3, 4, 5].map(n => opt(n, `${n}: ${PRI[n]}`))] }];
    },
    run: async v => { if (v.priority) v.priority = Number(v.priority); const e = await api('/queue', { method: 'POST', json: v }); closeModal(); toast(`Token ${e.token}, priority ${e.priority} (${PRI[e.priority]})`); if (location.hash === '#/queue') route(); else location.hash = '#/queue'; },
  },
  admit: {
    title: 'Admit patient', submit: 'Admit patient',
    fields: async c => {
      const wards = await api('/wards');
      const beds = wards.flatMap(w => w.beds.filter(b => b.status === 'available').map(b => opt(b.id, `${w.name}: ${b.label}`)));
      if (!beds.length) throw new Error('No beds are available. Mark cleaned beds as available on the Wards page.');
      return [
        { name: 'patient_id', label: 'Patient', type: 'select', options: await patientOpts(), value: c.patient_id, required: true, full: true },
        { name: 'bed_id', label: 'Bed', type: 'select', options: beds, value: c.bed_id, required: true },
        { name: 'doctor_id', label: 'Doctor in charge', type: 'select', options: await doctorOpts(), required: true },
        { name: 'diagnosis', label: 'Admitting diagnosis', type: 'textarea', full: true }];
    },
    run: async v => { await api('/admissions', { method: 'POST', json: v }); done('Patient admitted'); },
  },
  discharge: {
    title: 'Discharge patient', submit: 'Discharge and create summary',
    fields: () => [
      { name: 'notes', label: 'Notes for the discharge summary', type: 'textarea', full: true },
      { name: 'follow_up_days', label: 'Follow-up review in (days)', type: 'number', value: 7, min: 0, max: 365 }],
    run: async (v, c) => { const a = await api(`/admissions/${c.id}/discharge`, { method: 'POST', json: v }); closeModal(); toast('Discharged. The bed is marked for cleaning.'); route(); showDoc('Discharge summary', a.discharge_summary); },
  },
  medicine: {
    title: 'Add medicine', submit: 'Add medicine',
    fields: () => [
      { name: 'name', label: 'Name and strength', required: true, full: true, placeholder: 'Paracetamol 500mg' },
      { name: 'stock', label: 'Units in stock', type: 'number', min: 0, required: true, span: 2 },
      { name: 'unit_price', label: 'Price per unit (₹)', type: 'number', step: '0.01', min: 0, required: true, span: 2 },
      { name: 'reorder_level', label: 'Reorder at', type: 'number', min: 0, value: 20, span: 2 },
      { name: 'batch_no', label: 'Batch number' }, { name: 'expiry_date', label: 'Expiry date', type: 'date' }],
    run: async v => { await api('/pharmacy/medicines', { method: 'POST', json: v }); done('Medicine added'); },
  },
  restock: {
    title: c => `Restock ${c.name}`, submit: 'Add stock',
    fields: () => [
      { name: 'quantity', label: 'Units received', type: 'number', min: 1, required: true, full: true },
      { name: 'batch_no', label: 'New batch number' }, { name: 'expiry_date', label: 'New expiry date', type: 'date' }],
    run: async (v, c) => { await api(`/pharmacy/medicines/${c.id}/restock`, { method: 'POST', json: v }); done('Stock updated'); },
  },
  invoice: {
    title: 'New invoice', submit: 'Create invoice',
    fields: async c => [
      { name: 'patient_id', label: 'Patient', type: 'select', options: await patientOpts(), value: c.patient_id, required: true, full: true },
      ...[1, 2, 3, 4].flatMap(i => [
        { name: 'd' + i, label: `Item ${i}`, span: 3, required: i === 1, placeholder: i === 1 ? 'Consultation' : '' },
        { name: 'q' + i, label: 'Qty', type: 'number', min: 1, value: 1, span: 1 },
        { name: 'p' + i, label: 'Price (₹)', type: 'number', step: '0.01', min: 0, span: 2, required: i === 1 }]),
      { name: 'discount_pct', label: 'Discount (%)', type: 'number', min: 0, max: 100, step: '0.1', value: 0, span: 3 },
      { name: 'tax_pct', label: 'Tax (%)', type: 'number', min: 0, max: 100, step: '0.1', value: 0, span: 3 }],
    run: async v => {
      const items = [1, 2, 3, 4].filter(i => v['d' + i]).map(i => {
        if (v['p' + i] == null) throw new Error(`Enter a price for item ${i}.`);
        return { description: v['d' + i], quantity: v['q' + i] || 1, unit_price: v['p' + i] };
      });
      if (!items.length) throw new Error('Add at least one item.');
      await api('/billing/invoices', { method: 'POST', json: { patient_id: v.patient_id, items, discount_pct: v.discount_pct || 0, tax_pct: v.tax_pct || 0 } });
      done('Invoice created');
    },
  },
  payment: {
    title: c => `Record payment, invoice #${c.id}`, submit: 'Record payment',
    fields: c => [
      { name: 'amount', label: 'Amount (₹)', type: 'number', step: '0.01', min: 0.01, value: c.balance, required: true, hint: `Balance due ${money(c.balance)}. Part payments are allowed.` },
      { name: 'method', label: 'Method', type: 'select', options: METHODS }],
    run: async (v, c) => { await api(`/billing/invoices/${c.id}/pay`, { method: 'POST', json: v }); done('Payment recorded'); },
  },
  claim: {
    title: c => `Insurance claim, invoice #${c.id}`, submit: 'Submit claim',
    fields: c => [
      { name: 'provider', label: 'Insurer', required: true, full: true },
      { name: 'amount', label: 'Claim amount (₹)', type: 'number', step: '0.01', min: 0.01, required: true, value: c.balance, full: true, hint: 'The claim reduces the balance only after the insurer approves it.' }],
    run: async (v, c) => { await api(`/billing/invoices/${c.id}/claim`, { method: 'POST', json: v }); done('Claim submitted'); },
  },
  user: {
    title: 'Add staff account', submit: 'Create account',
    fields: () => [
      { name: 'full_name', label: 'Full name', required: true, full: true }, { name: 'email', label: 'Email', type: 'email', required: true },
      { name: 'role', label: 'Role', type: 'select', required: true, options: Object.entries(ROLE_LABEL).map(([k, t]) => opt(k, t)) },
      { name: 'password', label: 'Temporary password', type: 'password', required: true, full: true, hint: 'At least 8 characters.' }],
    run: async v => { await api('/auth/register', { method: 'POST', json: v }); done('Account created'); },
  },
  doctor: {
    title: 'Add doctor', submit: 'Add doctor',
    fields: () => [
      { name: 'full_name', label: 'Full name', required: true, full: true },
      { name: 'specialization', label: 'Specialization', required: true }, { name: 'department', label: 'Department', required: true }],
    run: async v => { await api('/doctors', { method: 'POST', json: v }); done('Doctor added'); },
  },
  ward: {
    title: 'Add ward', submit: 'Add ward',
    fields: () => [{ name: 'name', label: 'Ward name', required: true },
      { name: 'kind', label: 'Type', type: 'select', options: ['general', 'icu', 'emergency', 'maternity'].map(k => opt(k, k.toUpperCase() === 'ICU' ? 'ICU' : k[0].toUpperCase() + k.slice(1))) }],
    run: async v => { await api('/wards', { method: 'POST', json: v }); done('Ward added'); },
  },
  bed: {
    title: c => `Add bed to ${c.name}`, submit: 'Add bed',
    fields: () => [{ name: 'label', label: 'Bed label', required: true, full: true, placeholder: 'A-07' }],
    run: async (v, c) => { await api(`/wards/${c.id}/beds`, { method: 'POST', json: v }); done('Bed added'); },
  },
  login: {
    run: async v => { const t = await api('/auth/login', { method: 'POST', form: { username: v.email, password: v.password } }); await startSession(t.access_token); },
  },
  setup: {
    run: async v => {
      await api('/auth/register', { method: 'POST', json: { ...v, role: 'admin' } });
      const t = await api('/auth/login', { method: 'POST', form: { username: v.email, password: v.password } });
      await startSession(t.access_token);
    },
  },
};

async function openForm(name, ctx = {}) {
  const spec = FORMS[name];
  let fields;
  try { fields = await (typeof spec.fields === 'function' ? spec.fields(ctx) : spec.fields); }
  catch (e) { return toast(e.message, 'bad'); }
  currentForm = { name, ctx };
  const title = typeof spec.title === 'function' ? spec.title(ctx) : spec.title;
  openModal(title, html`<form data-form="${name}"><div class="grid">${fields.map(fieldHtml)}</div>${spec.extra ? spec.extra(ctx) : ''}
    <p class="form-error" role="alert"></p>
    <div class="actions">${btn('Cancel', 'close-modal', {}, 'ghost')}<button class="btn primary">${spec.submit || 'Save'}</button></div></form>`, name === 'invoice');
}
function showDoc(title, text) {
  openModal(title, html`<pre class="doc">${text}</pre><div class="actions"><button class="btn" onclick="window.print()">Print</button>${btn('Close', 'close-modal', {}, 'primary')}</div>`, true);
}

// ---------- event delegation
const ACTIONS = {
  'close-modal': () => closeModal(),
  'nav-toggle': () => $('#side')?.classList.toggle('open'),
  logout: () => logout(),
  form: d => openForm(d.form, d.ctx ? JSON.parse(d.ctx) : {}),
  tab: d => { UI.tabs[d.key] = d.v; route(); },
  'force-rx': async () => { await api('/pharmacy/prescriptions?force=true', { method: 'POST', json: pendingRx }); pendingRx = null; done('Prescription saved with override'); },
  'queue-status': async d => { await api(`/queue/${d.id}/status`, { method: 'PATCH', json: { status: d.status } }); route(); },
  'appt-status': async d => { await api(`/appointments/${d.id}/status`, { method: 'PATCH', json: { status: d.status } }); route(); },
  dispense: async d => { await api(`/pharmacy/prescriptions/${d.id}/dispense`, { method: 'POST' }); toast('Dispensed'); route(); },
  'bed-status': async d => { await api(`/beds/${d.id}/status`, { method: 'PATCH', json: { status: d.status } }); route(); },
  'claim-decision': async d => { await api(`/billing/invoices/${d.id}/claim/decision`, { method: 'POST', json: { approved: d.ok === '1' } }); route(); },
  'user-update': async d => { await api(`/admin/users/${d.id}`, { method: 'PATCH', json: d.unlock ? { unlock: true } : { is_active: d.active === '1' } }); route(); },
  'read-note': async d => { await api(`/notifications/${d.id}/read`, { method: 'POST' }); route(); },
  'read-all': async () => { await api('/notifications/read-all', { method: 'POST' }); route(); },
  'view-summary': async d => { const a = (await api('/admissions?status=discharged')).find(x => String(x.id) === d.id); showDoc('Discharge summary', a?.discharge_summary || 'No summary available.'); },
  'export-csv': async () => {
    const text = await api('/billing/export.csv'); const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([text], { type: 'text/csv' })); a.download = 'invoices.csv'; a.click(); URL.revokeObjectURL(a.href);
  },
  'find-slots': async () => {
    const f = $('form[data-form=appointment]'); const doc = f.doctor_id.value, day = f.day.value;
    if (!doc || !day) return toast('Choose a doctor and a day first.', 'warn');
    const r = await api(`/appointments/slots/${doc}?day=${day}`);
    $('#slots').innerHTML = r.free_slots.length ? r.free_slots.map(s => html`<button type="button" class="btn sm" data-act="pick-slot" data-t="${s}">${s.slice(11, 16)}</button>`.s).join('') : '<span class="muted">No free slots that day.</span>';
  },
  'pick-slot': d => { $('form[data-form=appointment]').scheduled_at.value = d.t.slice(0, 16); },
};
document.addEventListener('click', e => {
  if (e.target.classList?.contains('modal-back')) return closeModal();
  const el = e.target.closest('[data-act]'); if (!el || !ACTIONS[el.dataset.act]) return;
  e.preventDefault();
  Promise.resolve(ACTIONS[el.dataset.act](el.dataset, el)).catch(err => toast(err.message, 'bad'));
});
document.addEventListener('keydown', e => { if (e.key === 'Escape') closeModal(); });
document.addEventListener('submit', async e => {
  const form = e.target.closest('form[data-form]'); if (!form) return;
  e.preventDefault();
  const name = form.dataset.form, spec = FORMS[name], b = $('button.primary', form);
  const ctx = currentForm && currentForm.name === name ? currentForm.ctx : {};
  $('.form-error', form) && ($('.form-error', form).textContent = '');
  b.disabled = true;
  try { await spec.run(readForm(form), ctx, form); }
  catch (err) { const box = $('.form-error', form); if (box) box.textContent = err.message; else toast(err.message, 'bad'); }
  finally { b.disabled = false; }
});
document.addEventListener('change', e => {
  const el = e.target.closest('[data-change]'); if (!el) return;
  UI[el.dataset.change] = el.value; route();
});
let searchT;
document.addEventListener('input', e => {
  if (!e.target.matches('[data-search]')) return;
  clearTimeout(searchT); searchT = setTimeout(async () => { UI.q = e.target.value.trim(); const box = $('#ptable'); if (box) box.innerHTML = (await patientTable()).s; }, 250);
});

// ---------- live clocks: any [data-since] element counts up from a UTC timestamp
function tickClocks() {
  $$('[data-since]').forEach(el => {
    const sec = Math.max(0, Math.floor((Date.now() - utc(el.dataset.since)) / 1000));
    const h = Math.floor(sec / 3600), m = Math.floor(sec % 3600 / 60), ss = sec % 60;
    el.textContent = (h ? h + ':' + String(m).padStart(2, '0') : String(m).padStart(2, '0')) + ':' + String(ss).padStart(2, '0');
  });
}
setInterval(tickClocks, 1000);

// ---------- ECG monitor: a sweeping trace that beats at the patient's recorded heart rate
const gauss = (x, m, s) => Math.exp(-((x - m) ** 2) / (2 * s * s));
const beatShape = p => 0.1 * gauss(p, .16, .03) - 0.14 * gauss(p, .37, .009) + gauss(p, .4, .011) - 0.28 * gauss(p, .43, .011) + 0.22 * gauss(p, .68, .05);
function drawEcg(c, now) {
  const dpr = window.devicePixelRatio || 1, w = c.clientWidth, h = c.clientHeight; if (!w) return;
  if (c.width !== Math.round(w * dpr)) { c.width = Math.round(w * dpr); c.height = Math.round(h * dpr); }
  const g = c.getContext('2d'); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, w, h);
  const period = 60000 / (Number(c.dataset.hr) || 70), speed = 0.09, head = (now * speed) % w, base = h * 0.72, amp = h * 0.6;
  g.lineWidth = 2; g.lineJoin = 'round'; g.strokeStyle = getComputedStyle(c).color;
  let px = null, py = 0, pAge = 0;
  for (let x = 0; x <= w; x += 2) {
    const age = (head - x + w) % w, ts = now - age / speed, y = base - beatShape((((ts % period) + period) % period) / period) * amp;
    if (px !== null && age - pAge < 40) { g.globalAlpha = Math.max(0, 1 - age / w); g.beginPath(); g.moveTo(px, py); g.lineTo(x, y); g.stroke(); }
    px = x; py = y; pAge = age;
  }
  g.globalAlpha = 1;
}
let ecgRaf = 0;
function startEcg() {
  if (ecgRaf || !$('canvas.ecg')) return;
  const loop = t => { const cs = $$('canvas.ecg'); if (!cs.length) { ecgRaf = 0; return; } cs.forEach(c => drawEcg(c, REDUCED ? 1500 : t)); ecgRaf = REDUCED ? 0 : requestAnimationFrame(loop); };
  ecgRaf = requestAnimationFrame(loop);
}
const monitor = (v, name, compact = false) => html`<div class="monitor ${compact ? 'compact' : ''}">
  <canvas class="ecg ${v.risk_level || v.risk}" data-hr="${v.heart_rate}" aria-label="ECG trace at ${v.heart_rate} beats per minute"></canvas>
  <div class="mon-read">${name ? html`<strong>${name}</strong>` : ''}
    <div class="mon-hr"><span class="beat" style="animation-duration:${(60 / v.heart_rate).toFixed(2)}s">♥</span><b>${v.heart_rate}</b><small>bpm</small></div>
    <div class="mon-sub"><span>SpO₂ <b>${v.spo2}%</b></span><span>BP <b>${v.bp || v.systolic_bp + '/' + v.diastolic_bp}</b></span><span>NEWS2 <b>${v.news2 ?? v.news2_score}</b></span></div></div></div>`;

// ---------- realtime: server-sent events over fetch (keeps the token out of the URL)
const LIVE = { state: 'off', feed: [], abort: null, pending: false, timer: null, retry: null, wasDown: false };
const TOPIC_PAGES = { home: null, queue: ['queue', 'notification'], patient: ['vitals', 'lab', 'pharmacy', 'wards', 'billing', 'appointments'],
  appointments: ['appointments'], wards: ['wards'], pharmacy: ['pharmacy'], lab: ['lab'], billing: ['billing'], notifications: ['notification'], admin: [], calls: ['call', 'call_update', 'staff'], emergency: ['emergency_board', 'emergency'], workforce: ['staff'] };
function setLive(state) {
  LIVE.state = state; const el = $('#live'); if (!el) return;
  el.dataset.state = state; $('span', el).textContent = { live: 'Live', connecting: 'Connecting', retry: 'Reconnecting' }[state] || 'Offline';
}
async function connectLive() {
  disconnectLive(); if (!S.token) return;
  const ctl = new AbortController(); LIVE.abort = ctl; setLive('connecting');
  try {
    const r = await fetch('/events', { headers: { Authorization: 'Bearer ' + S.token }, signal: ctl.signal });
    if (!r.ok || !r.body) throw new Error('stream');
    setLive('live'); if (LIVE.wasDown) { LIVE.wasDown = false; scheduleRefresh(); updateBell(); }
    const reader = r.body.getReader(), dec = new TextDecoder(); let buf = '';
    for (;;) {
      const { done, value } = await reader.read(); if (done) break;
      buf += dec.decode(value, { stream: true });
      let i; while ((i = buf.indexOf('\n\n')) >= 0) {
        const line = buf.slice(0, i).split('\n').find(l => l.startsWith('data: ')); buf = buf.slice(i + 2);
        if (line) { try { handleEvent(JSON.parse(line.slice(6))); } catch { /* ignore a bad frame */ } }
      }
    }
  } catch { /* fall through to reconnect */ }
  if (ctl.signal.aborted || !S.user) return;
  LIVE.wasDown = true; setLive('retry'); LIVE.retry = setTimeout(connectLive, 3000);
}
function disconnectLive() { LIVE.abort?.abort(); clearTimeout(LIVE.retry); LIVE.abort = null; }
const feedItem = ev => html`<li class="${ev.topic}" data-key="f${ev.at}${ev.text}"><time>${new Date(ev.at).toLocaleTimeString([], { hour12: false })}</time><i></i><span>${ev.text}</span></li>`;
function pushFeed(ev) {
  LIVE.feed.unshift(ev); LIVE.feed.length = Math.min(LIVE.feed.length, 30);
  const ul = $('#feed'); if (!ul) return;
  $('.feed-empty', ul)?.remove();
  const li = document.createElement('div'); li.innerHTML = feedItem(ev).s; const n = li.firstElementChild; if (!REDUCED) n.classList.add('enter');
  ul.prepend(n); while (ul.children.length > 30) ul.lastElementChild.remove();
}
function handleEvent(ev) {
  if (ev.topic === 'hello') return;
  if (typeof onTeamEvent === 'function' && ['call', 'call_update', 'emergency', 'emergency_board'].includes(ev.topic)) onTeamEvent(ev);
  if (ev.topic === 'notification') {
    updateBell();
    if (ev.level === 'critical') toast('Alert: ' + ev.text, 'bad'); else if (ev.level === 'warning' && !['admin', 'ceo'].includes(S.user.role)) toast(ev.text, 'warn');
  }
  if (ev.text) pushFeed(ev);
  const [, page = 'home', arg] = location.hash.split('/'), key = page === 'patients' && arg ? 'patient' : page, topics = TOPIC_PAGES[key];
  if (topics === undefined) return;
  if (key === 'patient' && ev.patient_id != null && String(ev.patient_id) !== arg) return;
  if (topics === null || topics.includes(ev.topic)) scheduleRefresh();
}
function scheduleRefresh() {
  if ($('.modal-back')) { LIVE.pending = true; return; }
  clearTimeout(LIVE.timer); LIVE.timer = setTimeout(() => route(), 500);
}

// ---------- session
async function startSession(token) {
  S.token = token; localStorage.setItem('ms_token', token);
  S.user = await api('/auth/me');
  location.hash = '#/home'; await boot();
}
function logout() { disconnectLive(); S.token = null; S.user = null; localStorage.removeItem('ms_token'); clearInterval(timer); clearInterval(bellTimer); location.hash = ''; boot(); }

// ---------- routing
const NAV = [
  { id: 'home', label: 'Overview', roles: '*' },
  { id: 'queue', label: 'OPD queue', roles: ['receptionist', 'doctor', 'nurse'] },
  { id: 'patients', label: 'Patients', roles: ['receptionist', 'doctor', 'nurse', 'pharmacist', 'lab_tech'] },
  { id: 'appointments', label: 'Appointments', roles: ['receptionist', 'doctor', 'nurse'] },
  { id: 'wards', label: 'Wards and beds', roles: ['doctor', 'nurse', 'receptionist'] },
  { id: 'pharmacy', label: 'Pharmacy', roles: ['pharmacist', 'doctor', 'nurse'] },
  { id: 'lab', label: 'Laboratory', roles: ['doctor', 'nurse', 'lab_tech'] },
  { id: 'billing', label: 'Billing', roles: ['receptionist'] },
  { id: 'calls', label: 'Team calls', roles: '*' },
  { id: 'emergency', label: 'Emergency', roles: '*' },
  { id: 'workforce', label: 'Workforce', roles: ['ceo'] },
  { id: 'notifications', label: 'Alerts', roles: '*' },
  { id: 'admin', label: 'Administration', roles: ['admin'] },
];
const can = roles => roles === '*' || S.user.role === 'admin' || roles.includes(S.user.role);

function shell() {
  $('#app').innerHTML = html`<div class="shell">
    <aside class="side" id="side"><div class="brand">MediSync</div>
      <nav aria-label="Main">${NAV.filter(n => can(n.roles)).map(n => html`<a href="#/${n.id}" data-nav="${n.id}">${n.label}${n.id === 'notifications' ? raw('<span id="bell" class="count" hidden></span>') : ''}</a>`)}</nav>
      <div class="side-foot"><strong>${S.user.full_name}</strong>${ROLE_LABEL[S.user.role]}<br><button data-act="logout">Sign out</button></div></aside>
    <div class="main"><header class="top"><button class="icon-btn menu" data-act="nav-toggle" aria-label="Open menu">☰</button><h1 id="title"></h1><span id="live" class="live" data-state="connecting" title="Realtime connection to the hospital server"><i></i><span>Connecting</span></span><div class="top-actions" id="top-actions"></div><button class="btn sm ghost" id="sound" data-act="sound" title="Alarm sound for emergencies"></button><button class="duty" id="duty" data-act="duty" title="Toggle your duty status"></button></header>
      <div id="sos-banner" class="sos-banner" hidden role="status"></div>
      <main id="view" tabindex="-1"></main></div></div>`.s;
}
async function updateBell() {
  if (!S.user) return;
  try { const { count } = await api('/notifications/unread-count'); const b = $('#bell'); if (b) { b.hidden = !count; b.textContent = count; } } catch { /* ignore */ }
}
async function route() {
  if (!S.user) return;
  clearInterval(timer);
  const [, page = 'home', arg] = location.hash.split('/');
  const isDetail = page === 'patients' && arg;
  const nav = NAV.find(n => n.id === page);
  const view = $('#view'); if (!view) return;
  if (!nav || !can(nav.roles)) { location.hash = '#/home'; return; }
  $$('[data-nav]').forEach(a => a.classList.toggle('active', a.dataset.nav === page));
  $('#side').classList.remove('open');
  const my = ++navId;
  const fresh = hashChanged();
  const render = async first => {
    try {
      const res = await (isDetail ? PAGES.patient(arg) : PAGES[page]());
      if (my !== navId) return;
      const y = scrollY;
      $('#title').textContent = res.title;
      $('#top-actions').innerHTML = res.actions ? res.actions.s : '';
      const before = new Set($$('[data-key]', view).map(e => e.dataset.key));
      view.innerHTML = res.body.s;
      if (fresh) { view.classList.remove('fade'); void view.offsetWidth; view.classList.add('fade'); }
      else if (!REDUCED) $$('[data-key]', view).forEach(e => { if (!before.has(e.dataset.key)) e.classList.add('enter'); });
      animateCounters(view); tickClocks(); startEcg();
      if (!fresh || !first) scrollTo(0, y);
      document.title = res.title + ' · MediSync';
      if (res.refresh && first) timer = setInterval(() => { if (!$('.modal-back')) render(false); }, res.refresh);
    } catch (err) {
      if (my !== navId || !S.user) return;
      view.innerHTML = html`<div class="error-box"><strong>This page could not load.</strong><p>${err.message}</p>${btn('Try again', 'retry', {}, 'primary')}</div>`.s;
    }
  };
  if (fresh) view.innerHTML = '<p class="loading">Loading…</p>';
  await render(true); updateBell();
}
ACTIONS.retry = () => route();
let lastHash = null;
function hashChanged() { const changed = location.hash !== lastHash; lastHash = location.hash; return changed; }
window.addEventListener('hashchange', () => route());

// ---------- sign in / first-run setup
async function renderAuth() {
  let setup = false;
  try { setup = (await api('/auth/setup-status')).needs_setup; } catch (e) { $('#app').innerHTML = html`<div class="auth-form"><div class="error-box">${e.message}</div></div>`.s; return; }
  const f = (name, label, type = 'text') => fieldHtml({ name, label, type, required: true, full: true });
  $('#app').innerHTML = html`<div class="auth">
    <div class="auth-art"><div class="brand">MediSync</div><div><h2>One record for every patient, every department.</h2><p>Front desk, wards, pharmacy, lab and billing work from the same live data, so nobody re-types a thing or misses an urgent result.</p></div><span></span></div>
    <div class="auth-form">${setup
      ? html`<form data-form="setup"><h1>Set up MediSync</h1><p class="muted">Create the administrator account. You can add other staff afterwards.</p>${f('full_name', 'Your name')}${f('email', 'Email', 'email')}${f('password', 'Password (8+ characters)', 'password')}<p class="form-error" role="alert"></p><button class="btn primary" style="width:100%">Create administrator</button></form>`
      : html`<form data-form="login"><h1>Sign in</h1><p class="muted">Use the account your administrator created for you.</p>${f('email', 'Email', 'email')}${f('password', 'Password', 'password')}<p class="form-error" role="alert"></p><button class="btn primary" style="width:100%">Sign in</button></form>`}</div></div>`.s;
  currentForm = null;
}

async function boot() {
  if (S.token && !S.user) { try { S.user = await api('/auth/me'); } catch { S.token = null; localStorage.removeItem('ms_token'); } }
  if (!S.user) return renderAuth();
  shell(); connectLive(); if (typeof startTeamLayer === 'function') startTeamLayer(); clearInterval(bellTimer); bellTimer = setInterval(updateBell, 30000);
  if (!location.hash || location.hash === '#') location.hash = '#/home'; else route();
}
document.addEventListener('DOMContentLoaded', boot);
