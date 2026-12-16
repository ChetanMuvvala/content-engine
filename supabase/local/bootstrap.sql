-- Local development / test bootstrap for plain PostgreSQL.
--
-- Supabase already provides all of this: roles (anon, authenticated,
-- service_role), the auth schema, auth.users and auth.uid().
-- Do NOT run this file on a Supabase project.
--
-- Usage (plain PostgreSQL 16 with the vector extension installed):
--   psql "$DATABASE_URL" -f supabase/local/bootstrap.sql
--   psql "$DATABASE_URL" -f supabase/migrations/20261215000001_initial_schema.sql

do $$
begin
  if not exists (select 1 from pg_roles where rolname = 'anon') then
    execute 'create role anon nologin noinherit';
  end if;
  if not exists (select 1 from pg_roles where rolname = 'authenticated') then
    execute 'create role authenticated nologin noinherit';
  end if;
  if not exists (select 1 from pg_roles where rolname = 'service_role') then
    execute 'create role service_role nologin noinherit bypassrls';
  end if;
end
$$;

create schema if not exists auth;

create table if not exists auth.users (
  id uuid primary key default gen_random_uuid(),
  email text,
  raw_user_meta_data jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);

-- Mirrors Supabase's auth.uid(): reads the JWT subject from the request
-- settings that PostgREST / our tests set before running queries.
create or replace function auth.uid()
returns uuid
language sql
stable
as $$
  select coalesce(
    nullif(current_setting('request.jwt.claim.sub', true), ''),
    nullif(current_setting('request.jwt.claims', true), '')::jsonb ->> 'sub'
  )::uuid;
$$;

grant usage on schema auth to anon, authenticated, service_role;
grant select on table auth.users to service_role;
grant execute on function auth.uid() to anon, authenticated, service_role;
