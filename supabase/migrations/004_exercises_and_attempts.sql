-- Migration 4: Misconceptions, exercises, answer keys, and attempts (Phase 4)
-- Run this in Supabase Dashboard -> SQL Editor -> New query.

create table if not exists public.misconception_types (
  code text primary key,
  concept_code text not null references public.concepts (code),
  description text not null,
  remediation text not null
);

create table if not exists public.exercises (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid null references auth.users (id) on delete cascade,
  concept_code text not null references public.concepts (code),
  type text not null check (type in (
    'predict_output',
    'mcq',
    'find_bug',
    'fill_blank',
    'explain_code',
    'coding_problem'
  )),
  difficulty smallint not null default 1 check (difficulty between 1 and 3),
  prompt jsonb not null,
  source text not null check (source in ('seed', 'generated')),
  created_at timestamptz not null default now()
);

create index if not exists exercises_concept_type_idx
  on public.exercises (concept_code, type);

create table if not exists public.exercise_keys (
  exercise_id uuid primary key references public.exercises (id) on delete cascade,
  answer_key jsonb not null
);

create table if not exists public.attempts (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  exercise_id uuid not null references public.exercises (id) on delete cascade,
  idempotency_key uuid not null,
  answer text not null,
  correct boolean not null,
  score numeric(3, 2) not null check (score >= 0 and score <= 1),
  evaluator text not null,
  max_hint_level smallint not null default 0 check (max_hint_level between 0 and 5),
  feedback jsonb not null,
  created_at timestamptz not null default now(),
  unique (user_id, idempotency_key)
);

create index if not exists attempts_user_created_idx
  on public.attempts (user_id, created_at desc);

-- Enable Row Level Security on every new table.
alter table public.misconception_types enable row level security;
alter table public.exercises enable row level security;
alter table public.exercise_keys enable row level security;
alter table public.attempts enable row level security;

-- Reference table: any authenticated user may read misconception_types.
drop policy if exists misconception_types_select_all on public.misconception_types;
create policy misconception_types_select_all on public.misconception_types
  for select to authenticated
  using (true);

-- Exercises: authenticated users may read seed rows (owner_id is null) and their own rows.
drop policy if exists exercises_select_seed_or_own on public.exercises;
create policy exercises_select_seed_or_own on public.exercises
  for select to authenticated
  using (owner_id is null or (select auth.uid()) = owner_id);

-- exercise_keys: NO policy for authenticated (never client readable, T-05).

-- Attempts: authenticated users may read only their own rows.
drop policy if exists attempts_select_own on public.attempts;
create policy attempts_select_own on public.attempts
  for select to authenticated
  using ((select auth.uid()) = user_id);

-- Table privileges for PostgREST roles (required with Supabase new key types).
grant select on public.misconception_types, public.exercises, public.attempts to authenticated;
revoke all on public.exercise_keys from authenticated, anon;
grant select, insert, update, delete on public.misconception_types, public.exercises, public.exercise_keys, public.attempts to service_role;
