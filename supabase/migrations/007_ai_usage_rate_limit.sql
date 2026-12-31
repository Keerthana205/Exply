-- Migration 7: Shared Supabase-backed AI usage rate limiting (Vercel preparation - Phase A)
-- Run this in Supabase Dashboard -> SQL Editor -> New query.

create table if not exists public.ai_usage_events (
  id bigserial primary key,
  user_id uuid not null references auth.users (id) on delete cascade,
  created_at timestamptz not null default now()
);

create index if not exists ai_usage_events_user_created_idx
  on public.ai_usage_events (user_id, created_at desc);

-- Lock table strictly to backend service_role (never client-readable or client-writable).
alter table public.ai_usage_events enable row level security;
revoke all on table public.ai_usage_events from public, anon, authenticated;
grant select, insert, delete on table public.ai_usage_events to service_role;
grant usage, select on sequence public.ai_usage_events_id_seq to service_role;

create or replace function public.check_and_consume_ai_quota(
  p_user_id uuid,
  p_daily_limit int default 30,
  p_rpm_limit int default 10
)
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
  v_now timestamptz := now();
  v_daily_cutoff timestamptz := v_now - interval '24 hours';
  v_minute_cutoff timestamptz := v_now - interval '60 seconds';
  v_daily_used int;
  v_rpm_used int;
  v_oldest_daily timestamptz;
  v_oldest_minute timestamptz;
  v_daily_wait int := 0;
  v_minute_wait int := 0;
begin
  -- Serialize concurrent quota checks for the same user across serverless instances.
  perform pg_advisory_xact_lock(hashtextextended(p_user_id::text, 0));

  -- Prune expired events outside the rolling 24-hour window for this user.
  delete from public.ai_usage_events
   where user_id = p_user_id
     and created_at <= v_daily_cutoff;

  select count(*)::int, min(created_at)
    into v_daily_used, v_oldest_daily
    from public.ai_usage_events
   where user_id = p_user_id
     and created_at > v_daily_cutoff;

  select count(*)::int, min(created_at)
    into v_rpm_used, v_oldest_minute
    from public.ai_usage_events
   where user_id = p_user_id
     and created_at > v_minute_cutoff;

  if v_oldest_daily is not null then
    v_daily_wait := greatest(
      1,
      ceil(extract(epoch from ((v_oldest_daily + interval '24 hours') - v_now)))::int
    );
  end if;

  if v_oldest_minute is not null then
    v_minute_wait := greatest(
      1,
      ceil(extract(epoch from ((v_oldest_minute + interval '60 seconds') - v_now)))::int
    );
  end if;

  -- Reject without inserting when daily limit is exhausted.
  if v_daily_used >= p_daily_limit then
    return jsonb_build_object(
      'allowed', false,
      'reason', 'daily',
      'rpm_used', v_rpm_used,
      'rpm_limit', p_rpm_limit,
      'daily_used', v_daily_used,
      'daily_limit', p_daily_limit,
      'resets_in_seconds', v_minute_wait,
      'daily_resets_in_seconds', v_daily_wait,
      'retry_after', greatest(v_daily_wait, case when v_rpm_used >= p_rpm_limit then v_minute_wait else 0 end)
    );
  end if;

  -- Reject without inserting when per-minute limit is exhausted.
  if v_rpm_used >= p_rpm_limit then
    return jsonb_build_object(
      'allowed', false,
      'reason', 'minute',
      'rpm_used', v_rpm_used,
      'rpm_limit', p_rpm_limit,
      'daily_used', v_daily_used,
      'daily_limit', p_daily_limit,
      'resets_in_seconds', v_minute_wait,
      'daily_resets_in_seconds', v_daily_wait,
      'retry_after', v_minute_wait
    );
  end if;

  -- Consume exactly one slot atomically.
  insert into public.ai_usage_events (user_id, created_at)
  values (p_user_id, v_now);

  v_daily_used := v_daily_used + 1;
  v_rpm_used := v_rpm_used + 1;
  if v_oldest_daily is null then
    v_daily_wait := 86400;
  end if;
  if v_oldest_minute is null then
    v_minute_wait := 60;
  end if;

  return jsonb_build_object(
    'allowed', true,
    'reason', null,
    'rpm_used', v_rpm_used,
    'rpm_limit', p_rpm_limit,
    'daily_used', v_daily_used,
    'daily_limit', p_daily_limit,
    'resets_in_seconds', v_minute_wait,
    'daily_resets_in_seconds', v_daily_wait,
    'retry_after', 0
  );
end;
$$;

create or replace function public.get_ai_usage(
  p_user_id uuid,
  p_daily_limit int default 30,
  p_rpm_limit int default 10
)
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
  v_now timestamptz := now();
  v_daily_cutoff timestamptz := v_now - interval '24 hours';
  v_minute_cutoff timestamptz := v_now - interval '60 seconds';
  v_daily_used int;
  v_rpm_used int;
  v_oldest_daily timestamptz;
  v_oldest_minute timestamptz;
  v_daily_wait int := 0;
  v_minute_wait int := 0;
begin
  select count(*)::int, min(created_at)
    into v_daily_used, v_oldest_daily
    from public.ai_usage_events
   where user_id = p_user_id
     and created_at > v_daily_cutoff;

  select count(*)::int, min(created_at)
    into v_rpm_used, v_oldest_minute
    from public.ai_usage_events
   where user_id = p_user_id
     and created_at > v_minute_cutoff;

  if v_oldest_daily is not null then
    v_daily_wait := greatest(
      1,
      ceil(extract(epoch from ((v_oldest_daily + interval '24 hours') - v_now)))::int
    );
  end if;

  if v_oldest_minute is not null then
    v_minute_wait := greatest(
      1,
      ceil(extract(epoch from ((v_oldest_minute + interval '60 seconds') - v_now)))::int
    );
  end if;

  return jsonb_build_object(
    'rpm_used', v_rpm_used,
    'rpm_limit', p_rpm_limit,
    'daily_used', v_daily_used,
    'daily_limit', p_daily_limit,
    'resets_in_seconds', v_minute_wait,
    'daily_resets_in_seconds', v_daily_wait
  );
end;
$$;

revoke all on function public.check_and_consume_ai_quota(uuid, int, int) from public, anon, authenticated;
revoke all on function public.get_ai_usage(uuid, int, int) from public, anon, authenticated;
grant execute on function public.check_and_consume_ai_quota(uuid, int, int) to service_role;
grant execute on function public.get_ai_usage(uuid, int, int) to service_role;
