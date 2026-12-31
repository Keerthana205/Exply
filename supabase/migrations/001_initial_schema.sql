-- Migration 1: Core reference table (concepts) and learner_profiles
-- Run this in Supabase Dashboard -> SQL Editor -> New query.

create table if not exists public.concepts (
  code text primary key,
  name text not null unique,
  sort_order int not null unique,
  prerequisites text[] not null default '{}'
);

create table if not exists public.learner_profiles (
  user_id uuid primary key references auth.users (id) on delete cascade,
  self_level text not null default 'beginner' check (self_level in ('beginner', 'intermediate', 'advanced')),
  created_at timestamptz not null default now()
);

-- Enable Row Level Security on every table.
alter table public.concepts enable row level security;
alter table public.learner_profiles enable row level security;

-- Reference table: any authenticated user may read concepts.
drop policy if exists concepts_select_all on public.concepts;
create policy concepts_select_all on public.concepts
  for select to authenticated
  using (true);

-- Learner table: authenticated users may read only their own row.
-- Writes go through the backend using the secret key and verified token user_id.
drop policy if exists learner_profiles_select_own on public.learner_profiles;
create policy learner_profiles_select_own on public.learner_profiles
  for select to authenticated
  using ((select auth.uid()) = user_id);

-- Seed the fixed 12 Python concepts.
insert into public.concepts (code, name, sort_order, prerequisites) values
  ('variables_and_types', 'Variables and types', 1, '{}'),
  ('operators_and_expressions', 'Operators and expressions', 2, '{"variables_and_types"}'),
  ('conditionals', 'Conditionals', 3, '{"operators_and_expressions"}'),
  ('loops', 'Loops', 4, '{"conditionals"}'),
  ('strings', 'Strings', 5, '{"variables_and_types","loops"}'),
  ('lists', 'Lists', 6, '{"loops"}'),
  ('dicts_and_sets', 'Dictionaries and sets', 7, '{"lists"}'),
  ('functions', 'Functions', 8, '{"loops"}'),
  ('scope', 'Scope', 9, '{"functions"}'),
  ('recursion', 'Recursion', 10, '{"functions","conditionals"}'),
  ('exceptions', 'Exceptions', 11, '{"conditionals","functions"}'),
  ('basic_classes', 'Basic classes', 12, '{"functions","dicts_and_sets"}')
on conflict (code) do update set
  name = excluded.name,
  sort_order = excluded.sort_order,
  prerequisites = excluded.prerequisites;

-- Table privileges for PostgREST roles (required with Supabase new key types).
grant select on public.concepts, public.learner_profiles to authenticated;
grant select, insert, update, delete on public.concepts, public.learner_profiles to service_role;
