-- Fix: invited people planned as President, Vice President, Department Head or Project Head could not
-- be activated ("Only the Club Admin can change club roles or system access"). Activation runs from the
-- server with the service key, which is not a signed-in admin, so the role-change guard refused it.
-- Only a plain Member (no role change) got through.
--
-- The guard stays exactly as strict for everyone else. activate_pending_member() now marks the ONE member
-- it is activating for the length of its own transaction, and the guard lets that member's role be set
-- while they are still "Pending invitation". It does not loosen system-admin or ownership changes.
-- Safe to run more than once.

create or replace function app_private.protect_member_role_changes()
returns trigger language plpgsql security definer set search_path = '' as $$
begin
  if auth.jwt() is null then
    return case when tg_op = 'DELETE' then old else new end;
  end if;

  if tg_op = 'INSERT' then
    if new.is_club_owner then
      raise exception 'The club owner cannot be created here';
    end if;
    if new.is_club_admin and not app_private.is_owner() then
      raise exception 'Only the club owner can give system admin access';
    end if;
    return new;
  end if;

  if tg_op = 'DELETE' then
    if old.is_club_owner then
      raise exception 'The club owner cannot be removed';
    end if;
    if old.is_club_admin and not app_private.is_owner() then
      raise exception 'Only the club owner can remove a system admin';
    end if;
    return old;
  end if;

  if new.is_club_owner is distinct from old.is_club_owner then
    raise exception 'Club ownership cannot be changed here';
  end if;
  if new.is_club_admin is distinct from old.is_club_admin then
    if not app_private.is_owner() then
      raise exception 'Only the club owner can grant or revoke system admin access';
    end if;
    if old.is_club_owner then
      raise exception 'The club owner always keeps system admin access';
    end if;
  end if;
  if new.club_role is distinct from old.club_role and not app_private.is_admin() then
    -- The one exception: the invitation being activated right now, applying the role the admin planned.
    if not (
      old.status = 'Pending invitation'
      and coalesce(current_setting('app.activating_member', true), '') = old.id::text
    ) then
      raise exception 'Only the Club Admin can change club roles or system access';
    end if;
  end if;
  return new;
end
$$;

create or replace function public.activate_pending_member(p_member_id uuid) returns void
language plpgsql security definer set search_path = '' as $$
declare
  pl jsonb; prim text; extra text; scope text; nm text; admin_id uuid;
  dept_id uuid; proj_id uuid; pos_id uuid; item text; role_db text;
begin
  perform 1 from public.members where id = p_member_id and status = 'Pending invitation' for update;
  if not found then raise exception 'No pending member with this id'; end if;
  -- Tells the role guard which single member this transaction is activating.
  perform set_config('app.activating_member', p_member_id::text, true);

  select plan into pl from public.pending_plans where member_id = p_member_id;
  pl := coalesce(pl, '{}'::jsonb);
  prim := coalesce(nullif(pl->>'clubRole', ''), 'Member');
  if prim not in ('Member','Department Head','Project Head','Vice President','President') then prim := 'Member'; end if;
  extra := coalesce(pl->>'extraRole', '');
  if extra not in ('Member','Department Head','Project Head') or prim not in ('President','Vice President') then extra := ''; end if;
  scope := coalesce(pl->>'headScope', '');

  select created_by into admin_id from public.invitations
    where member_id = p_member_id order by created_at desc limit 1;
  if admin_id is null then
    select id into admin_id from public.members where is_club_admin order by created_at limit 1;
  end if;

  foreach nm in array array_remove(array[prim, extra], '') loop
    select id into pos_id from public.positions where name = nm;
    dept_id := null; proj_id := null;
    if nm = 'Department Head' then
      select id into dept_id from public.departments where name = scope;
      if dept_id is not null then
        update public.departments set head_member_id = p_member_id where id = dept_id;
        insert into public.member_departments (member_id, department_id, assigned_by)
          values (p_member_id, dept_id, admin_id) on conflict do nothing;
      end if;
    elsif nm = 'Project Head' then
      select id into proj_id from public.projects where name = scope;
      if proj_id is not null then
        update public.projects set project_lead_id = p_member_id where id = proj_id;
        insert into public.project_assignments (member_id, project_id, allocated_by, status, role_on_project)
          values (p_member_id, proj_id, admin_id, 'Active', 'Core') on conflict do nothing;
      end if;
    end if;
    if pos_id is not null and not (nm = 'Department Head' and dept_id is null) and not (nm = 'Project Head' and proj_id is null) then
      insert into public.member_positions (member_id, position_id, department_id, project_id, assigned_by)
        values (p_member_id, pos_id, dept_id, proj_id, admin_id) on conflict do nothing;
    end if;
  end loop;

  for item in select jsonb_array_elements_text(coalesce(pl->'departments', '[]'::jsonb)) loop
    select id into dept_id from public.departments where name = item;
    if dept_id is not null then
      insert into public.member_departments (member_id, department_id, assigned_by)
        values (p_member_id, dept_id, admin_id) on conflict do nothing;
    end if;
  end loop;
  for item in select jsonb_array_elements_text(coalesce(pl->'projects', '[]'::jsonb)) loop
    select id into proj_id from public.projects where name = item;
    if proj_id is not null then
      insert into public.project_assignments (member_id, project_id, allocated_by, status, role_on_project)
        values (p_member_id, proj_id, admin_id, 'Active', 'Core') on conflict do nothing;
    end if;
  end loop;

  role_db := case prim when 'Department Head' then 'Department head' when 'Project Head' then 'Project lead' else prim end;
  update public.members set club_role = role_db, status = 'Active' where id = p_member_id;
  delete from public.pending_plans where member_id = p_member_id;
  perform set_config('app.activating_member', '', true);
end $$;
revoke execute on function public.activate_pending_member(uuid) from public, anon, authenticated;
grant execute on function public.activate_pending_member(uuid) to service_role;
