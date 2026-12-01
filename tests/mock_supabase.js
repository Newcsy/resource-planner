// Browser tests only. Stands in for the Supabase library so the page can be tested without a database.
// It keeps tables in memory, applies the same who-can-write rules as db/schema.sql, and echoes writes back as live updates.
// The test replaces __SEED__ with planner data and serves this file in place of vendor/supabase-*.js.
window.supabase = (function () {
  var SEED = __SEED__;
  var USERS = {
    'admin@example.test': { id: 'u-admin', role: 'admin', name: 'Ada Admin' },
    'lead@example.test': { id: 'u-lead', role: 'lead', name: 'Lee Lead' },
    'viewer@example.test': { id: 'u-viewer', role: 'viewer', name: 'Vic Viewer' },
    'stranger@example.test': { id: 'u-stranger', role: null, name: '' }
  };
  var WRITE = { person_rates: ['admin'], pl_months: ['admin'], project_values: ['admin'], health_snapshots: ['admin'], bookings: ['admin', 'lead'], projects: ['admin', 'lead'], people: ['admin'], holidays: ['admin'], project_demand: ['admin'], settings: ['admin'] };
  var tables = { people: [], projects: [], bookings: [], holidays: [], app_users: [], project_demand: [], settings: [], person_rates: [], pl_months: [], project_values: [], health_snapshots: [] }, holId = 1;
  var RATES = ['u-admin'];  // sign-ins switched on to see rates (private.rate_viewers)
  SEED.forEach(function (pair) {
    var p = pair[0].split('/'), d = pair[1];
    if (p[0] === 'people') tables.people.push({ id: p[1], name: d.name, role: d.role, office: d.office, grp: d.group, fte: d.fte, sort: d.order, archived: !!d.archived });
    else if (p[0] === 'projects') tables.projects.push({ id: p[1], name: d.name, client: d.client, kind: d.kind, status: d.status, color: d.color, archived: !!d.archived });
    else if (p[0] === 'bookings') tables.bookings.push({ id: p[1], person_id: d.p, project_id: d.j, start_date: d.s, end_date: d.e, hours_day: d.h, pencilled: d.t === 'p', notes: d.n || null, billable: !d.nb });
    else if (pair[0] === 'meta/holidays') d.items.forEach(function (it) { tables.holidays.push({ id: holId++, office: it.office, day: it.d || null, week: it.w || null, hours: it.h || 8, name: it.name, source: it.src || null, needs_check: !!it.check }); });
  });
  tables.person_rates.push({ person_id: 's01', cost_rate: 90, sell_rate: 185, casual: false, productive_hours: 1496 }, { person_id: 's02', cost_rate: 70, sell_rate: 150, casual: false }, { person_id: 's05', cost_rate: 25, sell_rate: 60, casual: false });
  // A made-up pipeline job that needs more drafting than the sample team has, so the report has something to flag.
  tables.projects.push({ id: 'pl-1', job_no: '26-9999', name: '26-9999 Big Pipeline Job', client: 'Sample Client', kind: 'job', status: 'pipeline', color: 5, archived: false, value_aud: 2000000, win_prob: 0.8, start_date: '2026-12-07', duration_weeks: 20, hours_basis: 'priced', include: true });
  [['Drafting - Struct/Civil', 4000], ['Eng - Struct/Civil', 600], ['Offshore - Chennai', 900], ['Electrical & Controls', 200]].forEach(function (x) { tables.project_demand.push({ project_id: 'pl-1', grp: x[0], hours: x[1] }); });
  // values live in their own admin-only table, as in the database
  tables.projects.forEach(function (p) { if (p.value_aud != null) tables.project_values.push({ project_id: p.id, value_aud: p.value_aud }); delete p.value_aud; });
  tables.settings.push({ key: 'hiring', value: { short_fte: 1, min_weeks: 8, firm_win: 0.6, lead_weeks: 10, cover_fte: 0.5, spare_util: 0.7, spare_weeks: 6, near_weeks: 8, spare_horizon: 16 } });
  tables.settings.push({ key: 'bands', value: { 'default': [0.85, 1.05], 'Offshore - Chennai': [0.5, 0.75], 'Chennai': [0.5, 0.75] } });
  tables.settings.push({ key: 'estimate', value: { inhouse_share: 0.8, blended_rate: 173, split: { 'PM & Admin': 0.081, 'Leads & General Eng': 0.073, 'Eng - Struct/Civil': 0.137, 'Eng - Mech/Piping/Process': 0.069, 'Drafting - Struct/Civil': 0.374, 'Drafting - Piping/Mech/Process': 0.098, 'Offshore - Chennai': 0.152, 'Electrical & Controls': 0.017 } } });
  Object.keys(USERS).forEach(function (e) { var u = USERS[e]; if (u.role) tables.app_users.push({ user_id: u.id, email: e, name: u.name, role: u.role }); });

  var session = null, authSubs = [], handlers = [], statusCb = null;
  try { var kept = sessionStorage.getItem('mock-session'); if (kept) session = JSON.parse(kept); } catch (e) {}
  function role() { if (!session) return null; var u = tables.app_users.filter(function (r) { return r.user_id === session.user.id; })[0]; return u ? u.role : null; }
  function copy(x) { return JSON.parse(JSON.stringify(x)); }
  function emit(t, ev, n, o) { setTimeout(function () { handlers.forEach(function (h) { if (h.table === t) h.fn({ eventType: ev, new: n ? copy(n) : {}, old: o ? copy(o) : {} }); }); }, 5); }
  window.__calls = []; window.__tables = tables; window.__emit = emit;
  window.__link = function (st) { if (statusCb) statusCb(st); };

  function run(s) {
    var r = role(), rows = tables[s.t], denied = { data: null, error: { code: '42501', message: 'new row violates row-level security policy' } };
    window.__calls.push({ t: s.t, op: s.op, rows: s.rows ? copy(s.rows) : null });
    if (!session) return denied;
    if (s.op === 'select') {
      var out = !r ? [] : rows.filter(function (x) { return s.filters.every(function (f) { return f(x); }); });
      if ((s.t === 'person_rates' || s.t === 'pl_months' || s.t === 'health_snapshots') && RATES.indexOf(session.user.id) < 0) out = [];
      if (s.t === 'app_users' && r !== 'admin') out = out.filter(function (x) { return x.user_id === session.user.id; });
      if (s.t === 'project_values' && r !== 'admin') out = [];
      if (s.t === 'project_demand' && r !== 'admin' && r !== 'lead') out = [];
      if (s.t === 'projects' && r === 'viewer') out = out.filter(function (x) { return x.status !== 'pipeline' || tables.bookings.some(function (b) { return b.project_id === x.id; }); });
      out = copy(out);
      if (s.rng) out = out.slice(s.rng[0], s.rng[1] + 1);
      return { data: s.single ? (out[0] || null) : out, error: null };
    }
    var may = WRITE[s.t] && WRITE[s.t].indexOf(r) >= 0 && !(s.t === 'projects' && r === 'lead' && (s.rows || []).concat(rows.filter(function (x) { return s.filters.every(function (f) { return f(x); }); })).some(function (x) { return x.status === 'pipeline'; })) && ((s.t !== 'person_rates' && s.t !== 'pl_months') || RATES.indexOf(session.user.id) >= 0);
    var key = s.t === 'person_rates' || s.t === 'project_values' ? (s.t === 'project_values' ? 'project_id' : 'person_id') : s.t === 'pl_months' ? 'month' : s.t === 'health_snapshots' ? 'week' : 'id';
    if (s.op === 'upsert' || s.op === 'insert') {
      if (!may) return denied;
      var done = s.rows.map(function (row) {
        if (s.t === 'holidays') { var n = Object.assign({ id: holId++ }, row); rows.push(n); emit(s.t, 'INSERT', n); return n; }
        var i = rows.findIndex(function (x) { return s.t === 'project_demand' ? (x.project_id === row.project_id && x.grp === row.grp) : x[key] === row[key]; });
        var stamped = Object.assign({}, i >= 0 ? rows[i] : {}, row, { updated_by: session.user.id, updated_at: new Date().toISOString() });
        if (i >= 0) { rows[i] = stamped; emit(s.t, 'UPDATE', stamped); } else { rows.push(stamped); emit(s.t, 'INSERT', stamped); }
        return stamped;
      });
      return { data: copy(done), error: null };
    }
    if (s.op === 'update') {
      if (!may) return { data: [], error: null };
      var hit = rows.filter(function (x) { return s.filters.every(function (f) { return f(x); }); });
      hit.forEach(function (x) { Object.assign(x, s.rows[0]); emit(s.t, 'UPDATE', x); });
      return { data: copy(hit), error: null };
    }
    if (s.op === 'delete') {
      if (!may) return { data: [], error: null };
      var gone = rows.filter(function (x) { return s.filters.every(function (f) { return f(x); }); });
      gone.forEach(function (x) { rows.splice(rows.indexOf(x), 1); emit(s.t, 'DELETE', null, { id: x.id }); });
      return { data: copy(gone), error: null };
    }
  }
  function from(t) {
    var s = { t: t, op: 'select', filters: [], rows: null, single: false, rng: null };
    var b = {
      select: function () { return b; },
      upsert: function (r) { s.op = 'upsert'; s.rows = [].concat(r); return b; },
      update: function (r) { s.op = 'update'; s.rows = [r]; return b; },
      insert: function (r) { s.op = 'insert'; s.rows = [].concat(r); return b; },
      delete: function () { s.op = 'delete'; return b; },
      eq: function (c, v) { s.filters.push(function (x) { return String(x[c]) === String(v); }); return b; },
      gte: function (c, v) { s.filters.push(function (x) { return x[c] >= v; }); return b; },
      in: function (c, vs) { s.filters.push(function (x) { return vs.indexOf(x[c]) >= 0; }); return b; },
      order: function () { return b; },
      range: function (a, z) { s.rng = [a, z]; return b; },
      maybeSingle: function () { s.single = true; return b; },
      then: function (res, rej) { return new Promise(function (y) { setTimeout(function () { y(run(s)); }, 5); }).then(res, rej); }
    };
    return b;
  }
  var auth = {
    getSession: function () { return Promise.resolve({ data: { session: session }, error: null }); },
    signInWithPassword: function (c) {
      var u = USERS[c.email];
      if (!u || c.password !== 'correct horse') return Promise.resolve({ data: { session: null }, error: { message: 'Invalid login credentials' } });
      session = { user: { id: u.id, email: c.email } };
      try { sessionStorage.setItem('mock-session', JSON.stringify(session)); } catch (e) {}
      return Promise.resolve({ data: { session: session }, error: null });
    },
    signUp: function (c) {
      var u = USERS[c.email];
      if (!u || c.email === 'stranger@example.test') return Promise.resolve({ data: { user: null, session: null }, error: { message: 'Database error saving new user' } });
      session = { user: { id: u.id, email: c.email } };
      return Promise.resolve({ data: { user: session.user, session: session }, error: null });
    },
    updateUser: function (c) { window.__calls.push({ t: 'auth', op: 'updateUser', rows: [{ length: (c.password || '').length }] }); return Promise.resolve({ data: {}, error: null }); },
    signOut: function () { session = null; try { sessionStorage.removeItem('mock-session'); } catch (e) {} authSubs.forEach(function (f) { f('SIGNED_OUT', null); }); return Promise.resolve({ error: null }); },
    onAuthStateChange: function (f) { authSubs.push(f); return { data: { subscription: { unsubscribe: function () {} } } }; }
  };
  function channel() {
    var ch = {
      on: function (kind, filter, fn) { handlers.push({ table: filter.table, fn: fn }); return ch; },
      subscribe: function (cb) { statusCb = cb; setTimeout(function () { cb('SUBSCRIBED'); }, 10); return ch; }
    };
    return ch;
  }
  function rpc(name, args) {
    window.__calls.push({ t: 'rpc', op: name, rows: args ? [copy(args)] : null });
    var me = session && session.user.id, ok = me && RATES.indexOf(me) >= 0;
    var out = { data: null, error: null };
    if (name === 'rate_viewers') out.data = ok ? tables.app_users.filter(function (u) { return u.role === 'admin'; }).map(function (u) { return { user_id: u.user_id, email: u.email, name: u.name, can_see: RATES.indexOf(u.user_id) >= 0 }; }) : [];
    else if (name === 'set_rate_viewer') { if (!ok) out.error = { code: '42501' }; else if (args.on_off) { if (RATES.indexOf(args.who) < 0) RATES.push(args.who); } else RATES.splice(RATES.indexOf(args.who), 1); }
    else if (/^(signins|invite_signin|set_signin_role|set_signin_email|change_signin_domain|remove_signin)$/.test(name)) {
      var mine = me && tables.app_users.filter(function (u) { return u.user_id === me; })[0], INV = window.__invites || (window.__invites = []);
      if (!mine || mine.role !== 'admin') out.error = { code: '42501', message: 'only admins can manage sign-ins' };
      else if (name === 'signins') out.data = tables.app_users.map(function (u) { return { email: u.email, name: u.name, role: u.role, user_id: u.user_id, invited_at: null, last_sign_in: '2026-11-26T01:00:00Z', signed_up: true }; })
        .concat(INV.filter(function (i) { return !tables.app_users.some(function (u) { return u.email === i.email; }); }).map(function (i) { return { email: i.email, name: i.name, role: i.role, user_id: null, invited_at: '2026-11-27T01:00:00Z', last_sign_in: null, signed_up: false }; }));
      else if (name === 'invite_signin') { var e = String(args.p_email).trim().toLowerCase(); if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(e)) out.error = { code: 'P0001', message: 'that is not an email address' }; else if (tables.app_users.some(function (u) { return u.email === e; })) out.error = { code: 'P0001', message: 'that email already has a sign-in' }; else { INV = INV.filter(function (i) { return i.email !== e; }); INV.push({ email: e, name: args.p_name, role: args.p_role }); window.__invites = INV; } }
      else if (name === 'set_signin_role') { if (mine.email === args.p_email) out.error = { code: 'P0001', message: 'you cannot change your own role' }; else tables.app_users.concat(INV).forEach(function (u) { if (u.email === args.p_email) u.role = args.p_role; }); }
      else if (name === 'set_signin_email') tables.app_users.concat(INV).forEach(function (u) { if (u.email === args.p_old) u.email = String(args.p_new).trim().toLowerCase(); });
      else if (name === 'change_signin_domain') { var n = 0, f = String(args.p_from).replace(/^@/, ''), t = String(args.p_to).replace(/^@/, ''); tables.app_users.concat(INV).forEach(function (u) { if (u.email.split('@')[1] === f) { u.email = u.email.split('@')[0] + '@' + t; n++; } }); out.data = n; }
      else if (name === 'remove_signin') { if (mine.email === args.p_email) out.error = { code: 'P0001', message: 'you cannot remove your own sign-in' }; else { var gone = tables.app_users.filter(function (u) { return u.email === args.p_email; })[0]; tables.app_users = tables.app_users.filter(function (u) { return u.email !== args.p_email; }); if (args.keep_invite && gone && !INV.some(function (i) { return i.email === gone.email; })) INV.push({ email: gone.email, name: gone.name, role: gone.role }); if (!args.keep_invite) window.__invites = INV.filter(function (i) { return i.email !== args.p_email; }); } }
    }
    return new Promise(function (y) { setTimeout(function () { y(out); }, 5); });
  }
  return { createClient: function (url, key) { window.__client = { url: url, key: key }; return { auth: auth, from: from, channel: channel, rpc: rpc }; } };
})();
