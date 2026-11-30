-- Checks who can read and write what. Run by tests/run_db_tests.sh after the stub, the definition and the sample data (tests/sample_data.json).
-- Every check writes a line to test.results; the script ends by listing them and failing if any is wrong.
\set ON_ERROR_STOP on

create schema test;
create table test.results (n serial primary key, name text, ok boolean, detail text);

-- Runs one statement as a signed-in person (or as nobody when who is null) and records what happened:
-- ok = rows changed, none = ran but touched no rows, denied = refused, error = any other failure.
create function test.try(label text, who uuid, stmt text, expect text) returns void language plpgsql as $$
declare n bigint; outcome text;
begin
  perform set_config('request.jwt.claim.sub', coalesce(who::text, ''), true);
  if who is null then execute 'set local role anon'; else execute 'set local role authenticated'; end if;
  begin
    execute stmt;
    get diagnostics n = row_count;
    outcome := case when n > 0 then 'ok' else 'none' end;
  exception
    when insufficient_privilege then outcome := 'denied';
    when others then outcome := 'error: ' || sqlerrm;
  end;
  execute 'reset role';
  insert into test.results (name, ok, detail) values (label, outcome like expect || '%', outcome || ' (expected ' || expect || ')');
end $$;

-- Counts the rows a person can see in a table. -1 means refused outright.
create function test.sees(label text, who uuid, tbl text, expect bigint) returns void language plpgsql as $$
declare n bigint;
begin
  perform set_config('request.jwt.claim.sub', coalesce(who::text, ''), true);
  if who is null then execute 'set local role anon'; else execute 'set local role authenticated'; end if;
  begin
    execute 'select count(*) from ' || tbl into n;
  exception when insufficient_privilege then n := -1;
  end;
  execute 'reset role';
  insert into test.results (name, ok, detail) values (label, n = expect, n || ' rows (expected ' || expect || ')');
end $$;

create function test.is(label text, got text, expect text) returns void language sql as $$
  insert into test.results (name, ok, detail) values (label, got is not distinct from expect, coalesce(got, 'null') || ' (expected ' || expect || ')');
$$;

\set admin    '''00000000-0000-0000-0000-00000000000a'''
\set lead     '''00000000-0000-0000-0000-00000000000b'''
\set viewer   '''00000000-0000-0000-0000-00000000000c'''
\set stranger '''00000000-0000-0000-0000-00000000000d'''

insert into private.invites (email, name, role) values
  ('admin@example.test', 'Admin', 'admin'), ('lead@example.test', 'Lead', 'lead'), ('viewer@example.test', 'Viewer', 'viewer');
alter table auth.users disable trigger planner_check_invite;  -- the stranger is a sign-in with no access, set up directly
insert into auth.users (id, email) values
  (:admin, 'admin@example.test'), (:lead, 'lead@example.test'), (:viewer, 'viewer@example.test'), (:stranger, 'stranger@example.test');
alter table auth.users enable trigger planner_check_invite;

-- Sign-up by invitation
select test.is('invite: invited sign-ups get their role', (select string_agg(role, ',' order by role) from public.app_users), 'admin,lead,viewer');
select test.is('invite: marked as used', (select count(*)::text from private.invites where used_at is not null), '3');
do $$ begin
  begin insert into auth.users (email) values ('nobody@example.test');
    perform test.is('invite: an email not invited is refused', 'accepted', 'refused');
  exception when raise_exception then perform test.is('invite: an email not invited is refused', 'refused', 'refused'); end;
end $$;
select test.try('lead: cannot read invites', :lead, $$select * from private.invites$$, 'denied');

begin;

-- Reading
select test.sees('signed out: people refused',            null,      'public.people',     -1);
select test.sees('signed out: bookings refused',          null,      'public.bookings',   -1);
select test.sees('signed out: sign-ins refused',          null,      'public.app_users',  -1);
select test.sees('not on the list: sees no people',       :stranger, 'public.people',      0);
select test.sees('not on the list: sees no bookings',     :stranger, 'public.bookings',    0);
select test.sees('not on the list: sees no sign-ins',     :stranger, 'public.app_users',   0);
select test.sees('viewer: sees all people',               :viewer,   'public.people',      7);
select test.sees('viewer: sees all bookings',             :viewer,   'public.bookings',    8);
select test.sees('viewer: sees all holidays',             :viewer,   'public.holidays',    6);
select test.sees('viewer: sees all projects',             :viewer,   'public.projects',    5);
select test.sees('viewer: sees only own sign-in',         :viewer,   'public.app_users',   1);
select test.sees('viewer: sees no change log',            :viewer,   'public.change_log',  0);
select test.sees('lead: sees only own sign-in',           :lead,     'public.app_users',   1);
select test.sees('admin: sees every sign-in',             :admin,    'public.app_users',   3);

-- Viewer and strangers cannot write
select test.try('viewer: add booking refused', :viewer,
  $$insert into public.bookings (id, person_id, project_id, start_date, end_date, hours_day) values ('t1', 's04', 'j01', '2027-01-04', '2027-01-15', 8)$$, 'denied');
select test.try('viewer: change booking does nothing', :viewer, $$update public.bookings set hours_day = 4 where id = 'b001'$$, 'none');
select test.try('viewer: remove booking does nothing', :viewer, $$delete from public.bookings where id = 'b001'$$, 'none');
select test.try('not on the list: add booking refused', :stranger,
  $$insert into public.bookings (id, person_id, project_id, start_date, end_date, hours_day) values ('t2', 's04', 'j01', '2027-01-04', '2027-01-15', 8)$$, 'denied');
select test.try('signed out: add booking refused', null,
  $$insert into public.bookings (id, person_id, project_id, start_date, end_date, hours_day) values ('t3', 's04', 'j01', '2027-01-04', '2027-01-15', 8)$$, 'denied');

-- Lead books and manages projects
select test.try('lead: add booking', :lead,
  $$insert into public.bookings (id, person_id, project_id, start_date, end_date, hours_day) values ('t4', 's04', 'j01', '2027-01-04', '2027-01-15', 8)$$, 'ok');
select test.try('lead: save booking again (upsert)', :lead,
  $$insert into public.bookings (id, person_id, project_id, start_date, end_date, hours_day) values ('t4', 's04', 'j01', '2027-01-04', '2027-01-22', 6)
    on conflict (id) do update set end_date = excluded.end_date, hours_day = excluded.hours_day$$, 'ok');
select test.is('booking stamped with the lead who saved it', (select updated_by::text from public.bookings where id = 't4'), '00000000-0000-0000-0000-00000000000b');
select test.try('lead: add project', :lead, $$insert into public.projects (id, name, client) values ('jt1', 'Test job', 'Client')$$, 'ok');
select test.try('lead: remove booking', :lead, $$delete from public.bookings where id = 't4'$$, 'ok');
select test.is('change log has the add, the change and the removal',
  (select string_agg(action, ',' order by id) from public.change_log where table_name = 'bookings' and row_id = 't4'), 'insert,update,delete');
select test.is('change log names the lead',
  (select count(distinct user_id)::text || ':' || min(user_id::text) from public.change_log where row_id = 't4'), '1:00000000-0000-0000-0000-00000000000b');
select test.sees('lead: reads the change log', :lead, 'public.change_log where user_id is not null', 4);

-- Lead cannot touch admin things
select test.try('lead: add person refused', :lead, $$insert into public.people (id, name, office, grp) values ('pt1', 'New Person', 'Perth', 'PM & Admin')$$, 'denied');
select test.try('lead: change person does nothing', :lead, $$update public.people set grp = 'PM & Admin' where id = 's04'$$, 'none');
select test.try('lead: add holiday refused', :lead, $$insert into public.holidays (office, day, name) values ('Perth', '2027-06-08', 'Made up')$$, 'denied');
select test.try('lead: remove holiday does nothing', :lead, $$delete from public.holidays where office = 'Perth'$$, 'none');
select test.try('lead: make self admin does nothing', :lead, $$update public.app_users set role = 'admin' where user_id = '00000000-0000-0000-0000-00000000000b'$$, 'none');
select test.try('lead: add a sign-in refused', :lead, $$insert into public.app_users (user_id, email, role) values ('00000000-0000-0000-0000-00000000000d', 'stranger@example.test', 'admin')$$, 'denied');
select test.try('lead: write to the change log refused', :lead, $$insert into public.change_log (table_name, row_id, action) values ('bookings', 'x', 'insert')$$, 'denied');
select test.try('lead: wipe the change log refused', :lead, $$delete from public.change_log$$, 'denied');
select test.try('lead: change settings does nothing', :lead, $$update public.settings set value = '1'::jsonb$$, 'none');

-- Admin
select test.try('admin: add person', :admin, $$insert into public.people (id, name, office, grp) values ('pt1', 'New Person', 'Perth', 'PM & Admin')$$, 'ok');
select test.try('admin: add holiday', :admin, $$insert into public.holidays (office, day, name) values ('Perth', '2027-06-08', 'Made up')$$, 'ok');
select test.try('admin: remove holiday', :admin, $$delete from public.holidays where office = 'Perth' and day = '2027-06-08'$$, 'ok');
select test.try('admin: add a sign-in', :admin, $$insert into public.app_users (user_id, email, role) values ('00000000-0000-0000-0000-00000000000d', 'stranger@example.test', 'viewer')$$, 'ok');
select test.try('admin: priced hours for a job', :admin, $$insert into public.project_demand (project_id, grp, hours) values ('j01', 'Drafting - Struct/Civil', 1200)$$, 'ok');
select test.try('admin: change a setting', :admin, $$insert into public.settings (key, value) values ('hiring_lead_weeks', '10'::jsonb)$$, 'ok');

-- The database refuses bad data whoever sends it
select test.try('booking that starts on a Wednesday refused', :admin,
  $$insert into public.bookings (id, person_id, project_id, start_date, end_date, hours_day) values ('t5', 's04', 'j01', '2027-01-06', '2027-01-11', 30)$$, 'error');
select test.try('booking that ends before it starts refused', :admin,
  $$insert into public.bookings (id, person_id, project_id, start_date, end_date, hours_day) values ('t6', 's04', 'j01', '2027-01-11', '2027-01-04', 8)$$, 'error');
select test.try('booking for someone who does not exist refused', :admin,
  $$insert into public.bookings (id, person_id, project_id, start_date, end_date, hours_day) values ('t7', 'nobody', 'j01', '2027-01-04', '2027-01-15', 8)$$, 'error');
select test.try('person in an unknown office refused', :admin, $$insert into public.people (id, name, office, grp) values ('pt2', 'X', 'Sydney', 'PM & Admin')$$, 'error');
select test.try('holiday on a Saturday refused', :admin, $$insert into public.holidays (office, day, name) values ('Perth', '2027-06-12', 'Weekend')$$, 'error');
select test.try('same holiday twice refused', :admin, $$insert into public.holidays (office, day, name) values ('Perth', '2027-06-07', 'Again')$$, 'error');

-- The role function is not reachable when signed out, and live updates cover the four schedule tables
select test.try('signed out: role function refused', null, $$select private.app_role()$$, 'denied');
select test.is('live updates cover the schedule tables',
  (select string_agg(tablename, ',' order by tablename) from pg_publication_tables where pubname = 'supabase_realtime'), 'bookings,holidays,people,projects');
select test.is('every public table has row-level security on',
  (select count(*)::text from pg_tables where schemaname = 'public' and not rowsecurity), '0');

commit;


-- Rates: only admins switched on can see or change them
insert into private.rate_viewers (user_id) values (:admin);
insert into public.person_rates (person_id, cost_rate, sell_rate) values ('s01', 80, 160);
select test.sees('rates: admin switched on sees them', :admin, 'public.person_rates', 1);
select test.sees('rates: lead sees none', :lead, 'public.person_rates', 0);
select test.sees('rates: viewer sees none', :viewer, 'public.person_rates', 0);
select test.try('rates: lead cannot add', :lead, $$insert into public.person_rates (person_id, cost_rate, sell_rate) values ('s02', 1, 1)$$, 'denied');
select test.try('rates: admin can change', :admin, $$update public.person_rates set sell_rate = 170 where person_id = 's01'$$, 'ok');
select test.try('rates: lead cannot switch themselves on', :lead, $$select public.set_rate_viewer('00000000-0000-0000-0000-00000000000b', true)$$, 'denied');
select test.try('rates: lead cannot list who sees rates', :lead, $$select * from public.rate_viewers() where true$$, 'none');
select test.try('rates: admin cannot remove themselves', :admin, $$select public.set_rate_viewer('00000000-0000-0000-0000-00000000000a', false)$$, 'error');
\pset format aligned
select n, case when ok then 'PASS' else 'FAIL' end as result, name, detail from test.results order by n;
select count(*) filter (where ok) as passed, count(*) filter (where not ok) as failed from test.results \gset
\echo :passed passed, :failed failed
do $$ begin if exists (select 1 from test.results where not ok) then raise exception 'permission checks failed'; end if; end $$;
