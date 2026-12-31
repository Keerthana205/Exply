-- Migration 6: Enforce foreign key on public.evidence(exercise_id) -> public.exercises(id)
-- Fixes BUG-05 where migration 005's `ADD COLUMN IF NOT EXISTS ... REFERENCES ...`
-- was a no-op because migration 002 already created evidence.exercise_id without a FK.
-- Run this in Supabase Dashboard -> SQL Editor -> New query.

do $$
declare
  v_orphan_count bigint;
  v_col_type text;
  v_fk_exists boolean;
begin
  -- 1. Verify evidence.exercise_id exists and has type uuid.
  select data_type
    into v_col_type
    from information_schema.columns
   where table_schema = 'public'
     and table_name = 'evidence'
     and column_name = 'exercise_id';

  if v_col_type is null then
    raise exception 'Column public.evidence.exercise_id does not exist.';
  end if;

  if v_col_type <> 'uuid' then
    raise exception 'Expected public.evidence.exercise_id to be uuid, got %.', v_col_type;
  end if;

  -- 2. Abort safely if any orphaned references exist (never silently delete/modify user data).
  select count(*)
    into v_orphan_count
    from public.evidence e
   where e.exercise_id is not null
     and not exists (
       select 1
         from public.exercises ex
        where ex.id = e.exercise_id
     );

  if v_orphan_count > 0 then
    raise exception
      'Cannot add foreign key: found % orphaned public.evidence row(s) referencing missing public.exercises.id values.',
      v_orphan_count;
  end if;

  -- 3. Check whether a FK from public.evidence(exercise_id) -> public.exercises(id) already exists.
  select exists (
    select 1
      from pg_constraint c
      join pg_attribute src_att
        on src_att.attrelid = c.conrelid
       and src_att.attnum = any(c.conkey)
      join pg_attribute ref_att
        on ref_att.attrelid = c.confrelid
       and ref_att.attnum = any(c.confkey)
     where c.contype = 'f'
       and c.conrelid = 'public.evidence'::regclass
       and c.confrelid = 'public.exercises'::regclass
       and array_length(c.conkey, 1) = 1
       and array_length(c.confkey, 1) = 1
       and src_att.attname = 'exercise_id'
       and ref_att.attname = 'id'
  ) into v_fk_exists;

  if not v_fk_exists then
    alter table public.evidence
      add constraint evidence_exercise_id_fk
      foreign key (exercise_id)
      references public.exercises (id)
      on delete set null;
  end if;
end
$$;
