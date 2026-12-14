-- SceneryX: let a pilot delete ONLY their own leaderboard row ("Delete My Leaderboard Data").
-- Run once in Supabase > SQL Editor. Safe to run again.
--
-- How it works: each PC keeps a random secret in leaderboard_profile.json and sends only its
-- SHA-256 (delete_token_hash) with its row. Deleting goes through the function below, which deletes
-- one row only when the secret matches that hash. No DELETE permission is given to the public key,
-- so nobody can delete other pilots' rows or empty the table.

-- 1. Column that stores the hash of each pilot's secret
alter table public.leaderboard_pilots
  add column if not exists delete_token_hash text;

-- 2. Once set, the hash can never be replaced by a later upsert (someone else's app cannot take over a row)
create or replace function public.leaderboard_keep_delete_token_hash()
returns trigger
language plpgsql
as $$
begin
  if old.delete_token_hash is not null then
    new.delete_token_hash := old.delete_token_hash;
  end if;
  return new;
end;
$$;

drop trigger if exists leaderboard_keep_delete_token_hash on public.leaderboard_pilots;
create trigger leaderboard_keep_delete_token_hash
  before update on public.leaderboard_pilots
  for each row execute function public.leaderboard_keep_delete_token_hash();

-- 3. The only way to delete: give the pilot_id AND its secret
create or replace function public.delete_leaderboard_pilot(p_pilot_id text, p_token text)
returns boolean
language plpgsql
security definer
set search_path = public
as $$
declare
  n integer;
begin
  if p_pilot_id is null or p_token is null or length(p_token) < 32 then
    return false;
  end if;
  delete from public.leaderboard_pilots
   where pilot_id::text = p_pilot_id
     and delete_token_hash is not null
     and delete_token_hash = encode(sha256(convert_to(p_token, 'UTF8')), 'hex');
  get diagnostics n = row_count;
  return n > 0;
end;
$$;

revoke all on function public.delete_leaderboard_pilot(text, text) from public;
grant execute on function public.delete_leaderboard_pilot(text, text) to anon;

-- 4. Safety check: if an earlier "delete for anon" policy was created, remove it.
drop policy if exists "pilots can delete their row" on public.leaderboard_pilots;
