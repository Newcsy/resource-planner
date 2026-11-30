-- Local tests only. Stands in for the parts of a Supabase project that db/schema.sql relies on:
-- the anon and authenticated roles, the auth schema, auth.uid(), default table grants and the live-updates publication.

create role anon nologin;
create role authenticated nologin;

create schema auth;
create table auth.users (id uuid primary key default gen_random_uuid(), email text unique, last_sign_in_at timestamptz, updated_at timestamptz);
create table auth.identities (user_id uuid references auth.users (id) on delete cascade, provider text, identity_data jsonb, updated_at timestamptz);
create function auth.uid() returns uuid language sql stable
as $$ select nullif(current_setting('request.jwt.claim.sub', true), '')::uuid $$;
grant usage on schema auth to anon, authenticated;
grant execute on function auth.uid() to anon, authenticated;

-- Supabase gives both roles full rights on new public tables by default. The definition has to take them back.
grant usage on schema public to anon, authenticated;
alter default privileges in schema public grant all on tables to anon, authenticated;
alter default privileges in schema public grant all on sequences to anon, authenticated;

create publication supabase_realtime;
