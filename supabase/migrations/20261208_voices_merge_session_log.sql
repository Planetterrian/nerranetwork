-- Dec 8 2026: merge top-level keys into interview_runs.grok_session_log, atomically.
--
-- voices_append_take (Oct 28) made the studio's take appends atomic, but the
-- interview-complete and leg-event webhooks still read the whole log, awaited
-- other work, and wrote `{...log, their_keys}` back. A take appended in that
-- window was erased from local_takes / local_video_takes (a lost video listing
-- reads as camera_missing at publish). The Worker now sends only the keys it
-- owns; `||` keeps every other key as the row holds it, under the row lock.

create or replace function public.voices_merge_session_log(
  p_run uuid, p_patch jsonb
) returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
  merged jsonb;
begin
  if jsonb_typeof(p_patch) is distinct from 'object' then
    raise exception 'voices_merge_session_log: the patch must be a JSON object';
  end if;
  -- The take lists have their own atomic append; a merge never replaces them.
  if p_patch ? 'local_takes' or p_patch ? 'local_video_takes' then
    raise exception 'voices_merge_session_log: use voices_append_take for takes';
  end if;
  update interview_runs r
     set grok_session_log = coalesce(r.grok_session_log, '{}'::jsonb) || p_patch
   where r.id = p_run
  returning r.grok_session_log into merged;
  return merged;
end;
$$;

revoke all on function public.voices_merge_session_log(uuid, jsonb) from public;
revoke all on function public.voices_merge_session_log(uuid, jsonb) from anon, authenticated;
grant execute on function public.voices_merge_session_log(uuid, jsonb) to service_role;

comment on function public.voices_merge_session_log(uuid, jsonb) is
  'Dec 8 2026: merge top-level keys into interview_runs.grok_session_log without a read-and-write race (Worker webhooks).';
