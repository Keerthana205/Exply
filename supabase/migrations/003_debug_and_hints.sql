-- Migration 3: Progressive hints table (Phase 3)
-- Run this in Supabase Dashboard -> SQL Editor -> New query.

create table if not exists public.hints (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users (id) on delete cascade,
  session_id uuid null,
  exercise_id uuid null,
  level smallint not null check (level >= 1 and level <= 5),
  content text not null,
  created_at timestamptz not null default now(),
  constraint hints_exactly_one_target
    check ((session_id is not null) <> (exercise_id is not null)),
  constraint hints_session_owner_fk
    foreign key (session_id, user_id)
    references public.sessions (id, user_id)
    on delete cascade
);

create unique index if not exists hints_user_session_level_uidx
  on public.hints (user_id, session_id, level)
  where session_id is not null;

create unique index if not exists hints_user_exercise_level_uidx
  on public.hints (user_id, exercise_id, level)
  where exercise_id is not null;

create index if not exists hints_user_session_idx
  on public.hints (user_id, session_id, level asc)
  where session_id is not null;

-- Enable Row Level Security.
alter table public.hints enable row level security;

-- Authenticated users may read only their own rows.
drop policy if exists hints_select_own on public.hints;
create policy hints_select_own on public.hints
  for select to authenticated
  using ((select auth.uid()) = user_id);

-- Table privileges for PostgREST roles (required with Supabase new key types).
grant select on public.hints to authenticated;
grant select, insert, update, delete on public.hints to service_role;
