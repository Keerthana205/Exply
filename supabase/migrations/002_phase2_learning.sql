-- Migration 2: Learning sessions, messages, and append-only evidence log
-- Run this in Supabase Dashboard -> SQL Editor -> New query.

create table if not exists public.sessions (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  kind text not null check (kind in ('explain', 'mentor', 'debug')),
  title text not null,
  code_context text null,
  stuck_count smallint not null default 0 check (stuck_count >= 0),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (id, user_id)
);

create index if not exists sessions_user_updated_idx
  on public.sessions (user_id, updated_at desc);

create table if not exists public.messages (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  session_id uuid not null,
  role text not null check (role in ('user', 'assistant')),
  content jsonb not null,
  created_at timestamptz not null default now(),
  constraint messages_session_owner_fk
    foreign key (session_id, user_id)
    references public.sessions (id, user_id)
    on delete cascade
);

create index if not exists messages_session_created_idx
  on public.messages (session_id, created_at asc);

create table if not exists public.evidence (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  concept_code text not null references public.concepts (code),
  kind text not null check (kind in ('exposure', 'dialogue', 'attempt')),
  success boolean null,
  weight numeric(3, 2) not null default 0.00 check (weight >= 0 and weight <= 1),
  hint_level smallint not null default 0 check (hint_level >= 0 and hint_level <= 5),
  misconception_code text null,
  exercise_id uuid null,
  source_id uuid not null,
  occurred_at timestamptz not null default now(),
  unique (user_id, kind, source_id, concept_code)
);

create index if not exists evidence_user_concept_occurred_idx
  on public.evidence (user_id, concept_code, occurred_at desc);

-- Enable Row Level Security on every new table.
alter table public.sessions enable row level security;
alter table public.messages enable row level security;
alter table public.evidence enable row level security;

-- Authenticated users may read only their own rows.
-- Writes go through the backend using the secret key and verified token user_id.
drop policy if exists sessions_select_own on public.sessions;
create policy sessions_select_own on public.sessions
  for select to authenticated
  using ((select auth.uid()) = user_id);

drop policy if exists messages_select_own on public.messages;
create policy messages_select_own on public.messages
  for select to authenticated
  using ((select auth.uid()) = user_id);

drop policy if exists evidence_select_own on public.evidence;
create policy evidence_select_own on public.evidence
  for select to authenticated
  using ((select auth.uid()) = user_id);

-- Table privileges for PostgREST roles (required with Supabase new key types).
grant select on public.sessions, public.messages, public.evidence to authenticated;
grant select, insert, update, delete on public.sessions, public.messages, public.evidence to service_role;
