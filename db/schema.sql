-- Design Resource Planner: database definition for a Supabase project.
-- Run once on an empty project. Order: tables, helper functions, triggers, permissions, live updates.
-- Rules behind the checks are in the project document "Data model and rules".

create schema if not exists private;

-- ---------------------------------------------------------------- tables

-- Who may use the planner. A sign-in with no row here sees nothing.
create table public.app_users (
  user_id    uuid primary key references auth.users (id) on delete cascade,
  email      text not null,
  name       text not null default '',
  role       text not null default 'viewer' check (role in ('admin', 'lead', 'viewer')),
  created_at timestamptz not null default now()
);

create table public.people (
  id         text primary key,
  name       text not null,
  role       text not null default '',
  office     text not null check (office in ('Perth', 'Chennai', 'Manila')),
  grp        text not null check (grp in (
               'PM & Admin', 'Leads & General Eng', 'Eng - Struct/Civil', 'Eng - Mech/Piping/Process',
               'Drafting - Struct/Civil', 'Drafting - Piping/Mech/Process', 'Offshore - Chennai',
               'Electrical & Controls', 'Overhead (not counted)')),
  fte        numeric(3, 2) not null default 1 check (fte > 0 and fte <= 1),
  sort       integer,
  archived   boolean not null default false,
  updated_at timestamptz not null default now(),
  updated_by uuid
);

-- Jobs, admin time and leave. The pipeline columns stay empty for admin and leave.
create table public.projects (
  id             text primary key,
  job_no         text,
  name           text not null,
  client         text not null default '',
  kind           text not null default 'job' check (kind in ('job', 'admin', 'leave')),
  status         text not null default 'confirmed' check (status in ('confirmed', 'pipeline')),
  color          integer not null default 0,
  archived       boolean not null default false,
  value_aud      numeric(14, 2),
  win_prob       numeric(5, 4) check (win_prob between 0 and 1),
  start_date     date,
  duration_weeks integer check (duration_weeks > 0),
  hours_basis    text check (hours_basis in ('priced', 'estimated')),
  include        boolean not null default true,
  updated_at     timestamptz not null default now(),
  updated_by     uuid
);

-- Priced or estimated hours by group for a job.
create table public.project_demand (
  project_id text not null references public.projects (id) on delete cascade,
  grp        text not null check (grp in (
               'PM & Admin', 'Leads & General Eng', 'Eng - Struct/Civil', 'Eng - Mech/Piping/Process',
               'Drafting - Struct/Civil', 'Drafting - Piping/Mech/Process', 'Offshore - Chennai',
               'Electrical & Controls')),
  hours      numeric(10, 1) not null check (hours >= 0),
  updated_at timestamptz not null default now(),
  updated_by uuid,
  primary key (project_id, grp)
);

-- One person on one project for a run of whole weeks. Weeks are Monday dates.
-- Job and admin hours are hours per standard 40-hour week. Leave hours are actual hours off.
create table public.bookings (
  id         text primary key,
  person_id  text not null references public.people (id),
  project_id text not null references public.projects (id),
  start_date date not null,                -- first day; weekends and public holidays in the range don't count
  end_date   date not null,                -- last day
  hours_day  numeric not null check (hours_day > 0 and hours_day <= 24),  -- hours each working day (for leave, hours off)
  pencilled  boolean not null default false,
  notes      text check (char_length(notes) <= 2000),
  billable   boolean not null default true,      -- false: on the job but not billed (training, no budget); not counted as utilised
  updated_at timestamptz not null default now(),
  updated_by uuid,
  constraint bookings_dates_check check (end_date >= start_date)
);
create index bookings_person_idx on public.bookings (person_id);
create index bookings_project_idx on public.bookings (project_id);
create index bookings_end_date_idx on public.bookings (end_date);

-- Public holidays per office. Either a weekday date worth 8 hours, or a week with a number of hours.
create table public.holidays (
  id          bigint generated always as identity primary key,
  office      text not null check (office in ('Perth', 'Chennai', 'Manila')),
  day         date check (day is null or extract(isodow from day) < 6),
  week        date check (week is null or extract(isodow from week) = 1),
  hours       numeric(4, 1) not null default 8 check (hours > 0 and hours <= 40),
  name        text not null default 'Public holiday',
  source      text,
  needs_check boolean not null default false,
  updated_at  timestamptz not null default now(),
  updated_by  uuid,
  check ((day is null) <> (week is null)),
  unique (office, day)
);

create table public.settings (
  key        text primary key,
  value      jsonb not null,
  updated_at timestamptz not null default now(),
  updated_by uuid
);

-- Who changed what. Written by triggers only.
create table public.change_log (
  id         bigint generated always as identity primary key,
  at         timestamptz not null default now(),
  user_id    uuid,
  table_name text not null,
  row_id     text not null,
  action     text not null check (action in ('insert', 'update', 'delete')),
  before     jsonb,
  after      jsonb
);
create index change_log_at_idx on public.change_log (at desc);
create index change_log_row_idx on public.change_log (table_name, row_id);

-- ---------------------------------------------------------------- helper functions
-- Kept in the private schema, which the web API does not expose.

-- The signed-in person's role, or null when they are not on the list.
create or replace function private.app_role() returns text
language sql stable security definer set search_path = ''
as $$ select role from public.app_users where user_id = (select auth.uid()) $$;

-- Stamps every saved row with when and who.
create or replace function private.touch() returns trigger
language plpgsql set search_path = ''
as $$
begin
  new.updated_at := now();
  new.updated_by := (select auth.uid());
  return new;
end $$;

-- Copies the row before and after into change_log.
create or replace function private.log_change() returns trigger
language plpgsql security definer set search_path = ''
as $$
declare
  b jsonb := case when tg_op <> 'INSERT' then to_jsonb(old) end;
  a jsonb := case when tg_op <> 'DELETE' then to_jsonb(new) end;
begin
  insert into public.change_log (user_id, table_name, row_id, action, before, after)
  values ((select auth.uid()), tg_table_name, coalesce(a ->> 'id', b ->> 'id'), lower(tg_op), b, a);
  return coalesce(new, old);
end $$;

-- ---------------------------------------------------------------- triggers

create trigger people_touch         before insert or update on public.people         for each row execute function private.touch();
create trigger projects_touch       before insert or update on public.projects       for each row execute function private.touch();
create trigger project_demand_touch before insert or update on public.project_demand for each row execute function private.touch();
create trigger bookings_touch       before insert or update on public.bookings       for each row execute function private.touch();
create trigger holidays_touch       before insert or update on public.holidays       for each row execute function private.touch();
create trigger settings_touch       before insert or update on public.settings       for each row execute function private.touch();

create trigger people_log   after insert or update or delete on public.people   for each row execute function private.log_change();
create trigger projects_log after insert or update or delete on public.projects for each row execute function private.log_change();
create trigger bookings_log after insert or update or delete on public.bookings for each row execute function private.log_change();
create trigger holidays_log after insert or update or delete on public.holidays for each row execute function private.log_change();

-- ---------------------------------------------------------------- permissions
-- Nothing for people who are not signed in. Signed-in people are limited by the policies below.

revoke all on all tables in schema public from anon;
revoke all on all tables in schema public from authenticated;
grant usage on schema private to authenticated;
revoke all on all functions in schema private from public;
grant execute on function private.app_role() to authenticated;

grant select, insert, update, delete on
  public.people, public.projects, public.project_demand, public.bookings, public.holidays, public.settings, public.app_users
  to authenticated;
grant select on public.change_log to authenticated;

alter table public.app_users      enable row level security;
alter table public.people         enable row level security;
alter table public.projects       enable row level security;
alter table public.project_demand enable row level security;
alter table public.bookings       enable row level security;
alter table public.holidays       enable row level security;
alter table public.settings       enable row level security;
alter table public.change_log     enable row level security;

-- Everyone on the list can read the schedule.
create policy people_read         on public.people         for select to authenticated using ((select private.app_role()) is not null);
create policy projects_read       on public.projects       for select to authenticated using ((select private.app_role()) is not null);
create policy project_demand_read on public.project_demand for select to authenticated using ((select private.app_role()) is not null);
create policy bookings_read       on public.bookings       for select to authenticated using ((select private.app_role()) is not null);
create policy holidays_read       on public.holidays       for select to authenticated using ((select private.app_role()) is not null);
create policy settings_read       on public.settings       for select to authenticated using ((select private.app_role()) is not null);

-- Leads and admins book people and manage projects.
create policy bookings_write on public.bookings for all to authenticated
  using ((select private.app_role()) in ('admin', 'lead')) with check ((select private.app_role()) in ('admin', 'lead'));
create policy projects_write on public.projects for all to authenticated
  using ((select private.app_role()) in ('admin', 'lead')) with check ((select private.app_role()) in ('admin', 'lead'));

-- Admins only: people, holidays, priced hours, settings, sign-ins.
create policy people_write on public.people for all to authenticated
  using ((select private.app_role()) = 'admin') with check ((select private.app_role()) = 'admin');
create policy holidays_write on public.holidays for all to authenticated
  using ((select private.app_role()) = 'admin') with check ((select private.app_role()) = 'admin');
create policy project_demand_write on public.project_demand for all to authenticated
  using ((select private.app_role()) = 'admin') with check ((select private.app_role()) = 'admin');
create policy settings_write on public.settings for all to authenticated
  using ((select private.app_role()) = 'admin') with check ((select private.app_role()) = 'admin');

-- People see their own sign-in row. Admins see and manage all of them.
create policy app_users_read on public.app_users for select to authenticated
  using (user_id = (select auth.uid()) or (select private.app_role()) = 'admin');
create policy app_users_write on public.app_users for all to authenticated
  using ((select private.app_role()) = 'admin') with check ((select private.app_role()) = 'admin');

-- The change log is read by leads and admins, and written by triggers only.
create policy change_log_read on public.change_log for select to authenticated
  using ((select private.app_role()) in ('admin', 'lead'));

-- ---------------------------------------------------------------- live updates
-- Changes to these tables are pushed to every open planner.

alter publication supabase_realtime add table public.people, public.projects, public.bookings, public.holidays;

-- Sign-up by invitation. Only an email Greg has invited can create an account, and it gets the role it was invited with.
create table private.invites (
  email      text primary key,
  name       text not null default '',
  role       text not null default 'lead',
  invited_at timestamptz not null default now(),
  used_at    timestamptz
);
create function private.check_invite() returns trigger language plpgsql security definer set search_path = '' as $$
begin
  if not exists (select 1 from private.invites where email = lower(new.email)) then
    raise exception 'This email has not been invited to the planner' using errcode = 'P0001';
  end if;
  return new;
end $$;
create function private.apply_invite() returns trigger language plpgsql security definer set search_path = '' as $$
declare i private.invites;
begin
  select * into i from private.invites where email = lower(new.email);
  if found then
    insert into public.app_users (user_id, email, name, role) values (new.id, lower(new.email), i.name, i.role)
      on conflict (user_id) do nothing;
    update private.invites set used_at = now() where email = i.email;
  end if;
  return new;
end $$;
create trigger planner_check_invite before insert on auth.users for each row execute function private.check_invite();
create trigger planner_apply_invite after insert on auth.users for each row execute function private.apply_invite();
-- Rates and P&L. Cost and sell rates are seen only by sign-ins on private.rate_viewers (set by someone already on it),
-- not by every admin, because cost rates are close to pay.
create table private.rate_viewers (
  user_id  uuid primary key references auth.users (id) on delete cascade,
  added_at timestamptz not null default now()
);
create or replace function private.can_see_rates() returns boolean
language sql stable security definer set search_path = ''
as $$ select exists (select 1 from private.rate_viewers v join public.app_users u on u.user_id = v.user_id
                     where v.user_id = (select auth.uid()) and u.role = 'admin') $$;
grant execute on function private.can_see_rates() to authenticated;

create table public.person_rates (
  person_id  text primary key references public.people (id) on delete cascade,
  cost_rate  numeric check (cost_rate >= 0 and cost_rate <= 2000),   -- $ an hour it costs us
  sell_rate  numeric check (sell_rate >= 0 and sell_rate <= 2000),   -- $ an hour charged to clients
  casual     boolean not null default false,                         -- casuals are paid only for hours worked
  productive_hours numeric check (productive_hours > 0 and productive_hours <= 2080),  -- hours a year the cost rate is spread over
  borrowed   boolean not null default false,  -- from another department: left out of the profit and loss
  updated_at timestamptz not null default now(),
  updated_by uuid
);
create trigger person_rates_touch before insert or update on public.person_rates for each row execute function private.touch();
alter table public.person_rates enable row level security;
grant select, insert, update, delete on public.person_rates to authenticated;
create policy person_rates_all on public.person_rates for all to authenticated
  using ((select private.can_see_rates())) with check ((select private.can_see_rates()));

-- Who can see rates, for the page; and switching someone on or off (only by someone who can see rates, and only for admins).
create or replace function public.rate_viewers() returns table (user_id uuid, email text, name text, can_see boolean)
language sql stable security definer set search_path = ''
as $$ select u.user_id, u.email, u.name, exists (select 1 from private.rate_viewers v where v.user_id = u.user_id)
      from public.app_users u where u.role = 'admin' and (select private.can_see_rates()) order by u.name $$;
create or replace function public.set_rate_viewer(who uuid, on_off boolean) returns void
language plpgsql security definer set search_path = ''
as $$ begin
  if not (select private.can_see_rates()) then raise exception 'not allowed' using errcode = '42501'; end if;
  if who = (select auth.uid()) and not on_off then raise exception 'you cannot remove yourself' using errcode = 'P0001'; end if;
  if on_off then
    if not exists (select 1 from public.app_users where user_id = who and role = 'admin') then raise exception 'only admins can see rates' using errcode = 'P0001'; end if;
    insert into private.rate_viewers (user_id) values (who) on conflict do nothing;
  else delete from private.rate_viewers where user_id = who; end if;
end $$;
revoke execute on function public.rate_viewers(), public.set_rate_viewer(uuid, boolean) from public, anon;
grant execute on function public.rate_viewers(), public.set_rate_viewer(uuid, boolean) to authenticated;

-- Pipeline close-off and the profit and loss summary
alter table public.projects drop constraint if exists projects_status_check;
alter table public.projects add constraint projects_status_check check (status in ('confirmed', 'pipeline', 'lost'));
alter table public.projects add column won_on date, add column closed_on date;
create table public.pl_months (
  month      date primary key check (extract(day from month) = 1),
  budget     numeric check (budget >= 0),     -- budget by month (AUD)
  forecast   numeric check (forecast >= 0),   -- forecast by month (AUD)
  actual     numeric check (actual >= 0),     -- actual revenue from WIP; when blank the page uses booked hours
  updated_at timestamptz not null default now(),
  updated_by uuid
);
create trigger pl_months_touch before insert or update on public.pl_months for each row execute function private.touch();
alter table public.pl_months enable row level security;
grant select, insert, update, delete on public.pl_months to authenticated;
create policy pl_months_all on public.pl_months for all to authenticated
  using ((select private.can_see_rates())) with check ((select private.can_see_rates()));
alter table public.projects add column category text check (char_length(category) <= 80);  -- project category for the pipeline

-- Sign-ins, managed by admins on the planner's Sign-ins page: invite, change role, change email (for the move to new
-- company emails), reset a forgotten password (the person sets up again) and remove access.
create or replace function private.must_be_admin() returns void language plpgsql stable security definer set search_path = ''
as $$ begin
  if (select private.app_role()) is distinct from 'admin' then raise exception 'only admins can manage sign-ins' using errcode = '42501'; end if;
end $$;
create or replace function private.clean_email(e text) returns text language plpgsql immutable set search_path = ''
as $$ declare x text := lower(trim(coalesce(e, ''))); begin
  if x !~ '^[^@\s]+@[^@\s]+\.[^@\s]+$' then raise exception 'that is not an email address' using errcode = 'P0001'; end if;
  return x;
end $$;

-- Everyone with a sign-in, and invitations not used yet.
create or replace function public.signins() returns table (email text, name text, role text, user_id uuid, invited_at timestamptz, last_sign_in timestamptz, signed_up boolean, owner boolean)
language plpgsql stable security definer set search_path = ''
as $$ begin
  perform private.must_be_admin();
  return query
    select a.email, a.name, a.role, a.user_id, i.invited_at, u.last_sign_in_at, true, exists (select 1 from private.rate_viewers v where v.user_id = a.user_id)
      from public.app_users a join auth.users u on u.id = a.user_id left join private.invites i on i.email = a.email
    union all
    select i.email, i.name, i.role, null::uuid, i.invited_at, null::timestamptz, false, false
      from private.invites i where not exists (select 1 from public.app_users a where a.email = i.email)
    order by 2;
end $$;

-- Invite someone, or change the name and role on an invitation not used yet.
create or replace function public.invite_signin(p_email text, p_name text, p_role text) returns void
language plpgsql security definer set search_path = ''
as $$ declare e text := private.clean_email(p_email); begin
  perform private.must_be_admin();
  if p_role not in ('admin', 'lead', 'viewer') then raise exception 'unknown role' using errcode = 'P0001'; end if;
  if exists (select 1 from auth.users where lower(email) = e) then raise exception 'that email already has a sign-in' using errcode = 'P0001'; end if;
  insert into private.invites (email, name, role) values (e, coalesce(trim(p_name), ''), p_role)
    on conflict (email) do update set name = excluded.name, role = excluded.role, invited_at = now(), used_at = null;
end $$;

-- Change what someone can do. Admins can't change their own role, so there is always an admin.
create or replace function public.set_signin_role(p_email text, p_role text) returns void
language plpgsql security definer set search_path = ''
as $$ declare e text := lower(trim(p_email)); begin
  perform private.must_be_admin();
  if p_role not in ('admin', 'lead', 'viewer') then raise exception 'unknown role' using errcode = 'P0001'; end if;
  if exists (select 1 from public.app_users where email = e and user_id = (select auth.uid())) then raise exception 'you cannot change your own role' using errcode = 'P0001'; end if;
  update public.app_users set role = p_role where email = e;
  update private.invites set role = p_role where email = e;
  if p_role <> 'admin' then delete from private.rate_viewers v using public.app_users a where a.user_id = v.user_id and a.email = e; end if;
end $$;

-- Change the email someone signs in with. Their password, role and history stay the same; no email is sent.
create or replace function public.set_signin_email(p_old text, p_new text) returns void
language plpgsql security definer set search_path = ''
as $$ declare o text := lower(trim(p_old)); n text := private.clean_email(p_new); u uuid; begin
  perform private.must_be_admin();
  if o = n then return; end if;
  if exists (select 1 from auth.users where lower(email) = n) or exists (select 1 from private.invites where email = n) then
    raise exception 'that email is already in use' using errcode = 'P0001'; end if;
  select id into u from auth.users where lower(email) = o;
  if u is not null then
    update auth.users set email = n, updated_at = now() where id = u;
    update auth.identities set identity_data = jsonb_set(identity_data, '{email}', to_jsonb(n)), updated_at = now() where user_id = u and provider = 'email';
    update public.app_users set email = n where user_id = u;
  end if;
  update private.invites set email = n where email = o;
end $$;

-- Move everyone from one email domain to another, e.g. when the company changes. Returns how many changed.
create or replace function public.change_signin_domain(p_from text, p_to text) returns integer
language plpgsql security definer set search_path = ''
as $$ declare f text := lower(trim(both '@ ' from p_from)); t text := lower(trim(both '@ ' from p_to)); r record; c integer := 0; begin
  perform private.must_be_admin();
  if f = '' or t = '' or t !~ '^[^@\s]+\.[^@\s]+$' then raise exception 'enter both domains, e.g. dbmvircon.com' using errcode = 'P0001'; end if;
  for r in select email from public.app_users where email like '%@' || f union select email from private.invites where email like '%@' || f loop
    perform public.set_signin_email(r.email, split_part(r.email, '@', 1) || '@' || t); c := c + 1;
  end loop;
  return c;
end $$;

-- Remove someone's sign-in. With keep_invite, they can set up again with the same email (for a forgotten password).
create or replace function public.remove_signin(p_email text, keep_invite boolean) returns void
language plpgsql security definer set search_path = ''
as $$ declare e text := lower(trim(p_email)); u uuid; begin
  perform private.must_be_admin();
  select id into u from auth.users where lower(email) = e;
  if u = (select auth.uid()) then raise exception 'you cannot remove your own sign-in' using errcode = 'P0001'; end if;
  if keep_invite then
    if not exists (select 1 from private.invites where email = e) then
      insert into private.invites (email, name, role) select email, name, role from public.app_users where email = e; end if;
    update private.invites set used_at = null, invited_at = now() where email = e;
  else delete from private.invites where email = e; end if;
  if u is not null then delete from auth.users where id = u; end if;
end $$;

-- Keep the planner's copy of the email in step if a sign-in's email changes any other way.
create or replace function private.sync_signin_email() returns trigger language plpgsql security definer set search_path = ''
as $$ begin
  if new.email is distinct from old.email then update public.app_users set email = lower(new.email) where user_id = new.id; end if;
  return new;
end $$;
drop trigger if exists planner_sync_email on auth.users;
create trigger planner_sync_email after update of email on auth.users for each row execute function private.sync_signin_email();

revoke execute on function public.signins(), public.invite_signin(text, text, text), public.set_signin_role(text, text),
  public.set_signin_email(text, text), public.change_signin_domain(text, text), public.remove_signin(text, boolean) from public, anon;
grant execute on function public.signins(), public.invite_signin(text, text, text), public.set_signin_role(text, text),
  public.set_signin_email(text, text), public.change_signin_domain(text, text), public.remove_signin(text, boolean) to authenticated;
revoke execute on function private.must_be_admin(), private.clean_email(text), private.sync_signin_email() from public, anon, authenticated;

-- Access levels (Greg, 1 December 2026):
--   Owner  = admin switched on in private.rate_viewers: everything, including profit and loss and rates.
--   Admin  = admin: everything except profit and loss, including Pipeline and Sign-ins.
--   Leader = lead: books people, adds leave and jobs, sees the report; no Pipeline values, no profit and loss.
--   User   = viewer: the schedule and leave calendar only, read only.
-- A job's value (AUD) is kept in its own table that only admins can read or change.
create table if not exists public.project_values (
  project_id text primary key references public.projects (id) on delete cascade,
  value_aud numeric check (value_aud is null or value_aud >= 0),
  updated_at timestamptz not null default now()
);
alter table public.project_values enable row level security;
drop policy if exists project_values_admin on public.project_values;
create policy project_values_admin on public.project_values for all to authenticated
  using ((select private.app_role()) = 'admin') with check ((select private.app_role()) = 'admin');
grant select, insert, update, delete on public.project_values to authenticated;
insert into public.project_values (project_id, value_aud) select id, value_aud from public.projects where value_aud is not null
  on conflict (project_id) do update set value_aud = excluded.value_aud;
alter table public.projects drop column if exists value_aud;

-- Users see pipeline jobs only once someone is booked on them; leaders and admins see them all.
drop policy if exists projects_read on public.projects;
create policy projects_read on public.projects for select to authenticated using (
  (select private.app_role()) in ('admin', 'lead')
  or ((select private.app_role()) = 'viewer' and (status <> 'pipeline' or exists (select 1 from public.bookings b where b.project_id = projects.id))));
-- Leaders add and change jobs that are won or under way; pipeline jobs are for admins.
drop policy if exists projects_write on public.projects;
drop policy if exists projects_admin on public.projects;
drop policy if exists projects_lead_insert on public.projects;
drop policy if exists projects_lead_update on public.projects;
drop policy if exists projects_lead_delete on public.projects;
create policy projects_admin on public.projects for all to authenticated
  using ((select private.app_role()) = 'admin') with check ((select private.app_role()) = 'admin');
create policy projects_lead_insert on public.projects for insert to authenticated
  with check ((select private.app_role()) = 'lead' and status <> 'pipeline');
create policy projects_lead_update on public.projects for update to authenticated
  using ((select private.app_role()) = 'lead' and status <> 'pipeline') with check ((select private.app_role()) = 'lead' and status <> 'pipeline');
create policy projects_lead_delete on public.projects for delete to authenticated
  using ((select private.app_role()) = 'lead' and status <> 'pipeline');
-- Priced hours by group: leaders and admins (the report), not users.
drop policy if exists project_demand_read on public.project_demand;
create policy project_demand_read on public.project_demand for select to authenticated using ((select private.app_role()) in ('admin', 'lead'));
do $$ begin
  if exists (select 1 from pg_publication where pubname = 'supabase_realtime')
     and not exists (select 1 from pg_publication_tables where pubname = 'supabase_realtime' and tablename = 'project_values') then
    alter publication supabase_realtime add table public.project_values;
  end if;
end $$;

-- Health page (owner only): one row a week, so the page can show what moved since last week.
create table if not exists public.health_snapshots (
  week date primary key,
  data jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);
alter table public.health_snapshots enable row level security;
drop policy if exists health_snapshots_all on public.health_snapshots;
create policy health_snapshots_all on public.health_snapshots for all to authenticated
  using ((select private.can_see_rates())) with check ((select private.can_see_rates()));
grant select, insert, update, delete on public.health_snapshots to authenticated;
