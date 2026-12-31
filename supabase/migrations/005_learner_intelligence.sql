-- Migration 5: Derived learner knowledge states and misconceptions (Phase 5)
-- Run this in Supabase Dashboard -> SQL Editor -> New query.

-- Add optional exercise_id column to evidence if missing (helps deduplicate retries per item).
alter table public.evidence
  add column if not exists exercise_id uuid null references public.exercises (id) on delete set null;

create table if not exists public.concept_states (
  user_id uuid not null references auth.users (id) on delete cascade,
  concept_code text not null references public.concepts (code),
  status text not null default 'not_seen' check (status in (
    'not_seen',
    'exposed',
    'practising',
    'demonstrated',
    'retained'
  )),
  needs_review boolean not null default false,
  sufficiency text not null default 'low' check (sufficiency in ('low', 'medium', 'high')),
  demonstrated_at timestamptz null,
  last_evidence_at timestamptz null,
  rule_version int not null default 1,
  primary key (user_id, concept_code)
);

create table if not exists public.learner_misconceptions (
  user_id uuid not null references auth.users (id) on delete cascade,
  code text not null references public.misconception_types (code),
  status text not null default 'suspected' check (status in (
    'suspected',
    'recurring',
    'improving',
    'resolved',
    'disputed'
  )),
  occurrences int not null default 0,
  first_seen timestamptz not null default now(),
  last_seen timestamptz not null default now(),
  disputed_at timestamptz null,
  primary key (user_id, code)
);

create index if not exists concept_states_user_status_idx
  on public.concept_states (user_id, status);

create index if not exists learner_misconceptions_user_status_idx
  on public.learner_misconceptions (user_id, status);

-- Enable Row Level Security.
alter table public.concept_states enable row level security;
alter table public.learner_misconceptions enable row level security;

-- Authenticated users can read only their own derived states (no client writes).
drop policy if exists concept_states_select_own on public.concept_states;
create policy concept_states_select_own on public.concept_states
  for select to authenticated
  using ((select auth.uid()) = user_id);

drop policy if exists learner_misconceptions_select_own on public.learner_misconceptions;
create policy learner_misconceptions_select_own on public.learner_misconceptions
  for select to authenticated
  using ((select auth.uid()) = user_id);

-- Table privileges for PostgREST roles (required with Supabase new key types).
grant select on public.concept_states, public.learner_misconceptions to authenticated;
grant select, insert, update, delete on public.concept_states, public.learner_misconceptions to service_role;
