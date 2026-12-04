-- Rename and delete departments and projects (system admin only), each as one atomic step.
--
-- Rename: updates the name and every waiting invitation plan that mentions it (plans store names).
-- Delete: removes the department/project from its members, takes away the head post for it, and
-- removes it from waiting invitation plans. Tasks are kept; they only lose the link to it. A task whose
-- main scope was the deleted one moves to another scope it still has, or becomes club-wide if none is left
-- (a task must always have a valid scope). Nothing else is touched.
-- Safe to run more than once.

create or replace function public.rename_structure_item(p_kind text, p_id uuid, p_name text)
returns void language plpgsql security definer set search_path = '' as $$
declare v_old text; v_new text := btrim(coalesce(p_name, ''));
begin
  if not app_private.is_admin() then
    raise exception 'Only the system admin can rename a % .', p_kind;
  end if;
  if p_kind not in ('department', 'project') then raise exception 'Unknown kind %', p_kind; end if;
  if v_new = '' then raise exception 'Type a name first.'; end if;
  if char_length(v_new) > 80 then raise exception 'Keep the name under 80 characters.'; end if;

  if p_kind = 'department' then
    select name into v_old from public.departments where id = p_id for update;
    if not found then raise exception 'That department no longer exists.'; end if;
    if exists (select 1 from public.departments where lower(name) = lower(v_new) and id <> p_id) then
      raise exception 'A department called "%" already exists.', v_new;
    end if;
    update public.departments set name = v_new where id = p_id;
  else
    select name into v_old from public.projects where id = p_id for update;
    if not found then raise exception 'That project no longer exists.'; end if;
    if exists (select 1 from public.projects where lower(name) = lower(v_new) and id <> p_id) then
      raise exception 'A project called "%" already exists.', v_new;
    end if;
    update public.projects set name = v_new where id = p_id;
  end if;

  -- Waiting invitation plans refer to departments and projects by name.
  update public.pending_plans pl set plan = jsonb_set(
    pl.plan,
    case when p_kind = 'department' then '{departments}'::text[] else '{projects}'::text[] end,
    (select coalesce(jsonb_agg(case when e = to_jsonb(v_old) then to_jsonb(v_new) else e end), '[]'::jsonb)
       from jsonb_array_elements(pl.plan -> case when p_kind = 'department' then 'departments' else 'projects' end) e))
  where jsonb_typeof(pl.plan -> case when p_kind = 'department' then 'departments' else 'projects' end) = 'array'
    and (pl.plan -> case when p_kind = 'department' then 'departments' else 'projects' end) ? v_old;
  update public.pending_plans set plan = jsonb_set(plan, '{headScope}', to_jsonb(v_new))
    where plan ->> 'headScope' = v_old;
end
$$;

create or replace function public.delete_structure_item(p_kind text, p_id uuid)
returns void language plpgsql security definer set search_path = '' as $$
declare v_name text; t record; v_other_dept uuid; v_other_proj uuid; v_heads uuid[];
begin
  if not app_private.is_admin() then
    raise exception 'Only the system admin can delete a %.', p_kind;
  end if;
  if p_kind not in ('department', 'project') then raise exception 'Unknown kind %', p_kind; end if;

  if p_kind = 'department' then
    select name into v_name from public.departments where id = p_id for update;
    if not found then raise exception 'That department no longer exists.'; end if;
    v_heads := array(select member_id from public.member_positions where department_id = p_id
                     union select head_member_id from public.departments where id = p_id and head_member_id is not null);
    perform set_config('app.internal', 'on', true);
    for t in select id from public.tasks where department_id = p_id loop
      select department_id into v_other_dept from public.task_departments
       where task_id = t.id and department_id <> p_id order by department_id limit 1;
      select project_id into v_other_proj from public.task_projects
       where task_id = t.id order by project_id limit 1;
      if v_other_dept is not null then
        update public.tasks set department_id = v_other_dept where id = t.id;
      elsif v_other_proj is not null then
        update public.tasks set task_type = 'Project task', department_id = null, project_id = v_other_proj where id = t.id;
      else
        update public.tasks set task_type = 'Club-wide', department_id = null, project_id = null where id = t.id;
      end if;
    end loop;
    perform set_config('app.internal', '', true);
    delete from public.member_positions where department_id = p_id;
    delete from public.member_departments where department_id = p_id;
    update public.members set department_id = null where department_id = p_id;
    delete from public.departments where id = p_id;
  else
    select name into v_name from public.projects where id = p_id for update;
    if not found then raise exception 'That project no longer exists.'; end if;
    v_heads := array(select member_id from public.member_positions where project_id = p_id
                     union select project_lead_id from public.projects where id = p_id and project_lead_id is not null);
    perform set_config('app.internal', 'on', true);
    for t in select id from public.tasks where project_id = p_id loop
      select project_id into v_other_proj from public.task_projects
       where task_id = t.id and project_id <> p_id order by project_id limit 1;
      select department_id into v_other_dept from public.task_departments
       where task_id = t.id order by department_id limit 1;
      if v_other_proj is not null then
        update public.tasks set project_id = v_other_proj where id = t.id;
      elsif v_other_dept is not null then
        update public.tasks set task_type = 'Department task', project_id = null, department_id = v_other_dept where id = t.id;
      else
        update public.tasks set task_type = 'Club-wide', project_id = null, department_id = null where id = t.id;
      end if;
    end loop;
    perform set_config('app.internal', '', true);
    delete from public.member_positions where project_id = p_id;
    delete from public.project_assignments where project_id = p_id;
    delete from public.projects where id = p_id;
  end if;

  -- A head who no longer heads anything goes back to being a plain member.
  update public.members m set club_role = 'Member'
   where m.id = any(v_heads) and m.club_role = 'Head'
     and not exists (select 1 from public.member_positions mp join public.positions p on p.id = mp.position_id
                      where mp.member_id = m.id and p.name in ('Department Head', 'Project Head'))
     and not exists (select 1 from public.departments d where d.head_member_id = m.id)
     and not exists (select 1 from public.projects pr where pr.project_lead_id = m.id);
  insert into public.member_positions (member_id, position_id)
    select m.id, p.id from public.members m, public.positions p
     where m.id = any(v_heads) and m.club_role = 'Member' and p.name = 'Member'
    on conflict do nothing;

  -- Take the name out of waiting invitation plans.
  update public.pending_plans pl set plan = jsonb_set(
    pl.plan,
    case when p_kind = 'department' then '{departments}'::text[] else '{projects}'::text[] end,
    (pl.plan -> case when p_kind = 'department' then 'departments' else 'projects' end) - v_name)
  where jsonb_typeof(pl.plan -> case when p_kind = 'department' then 'departments' else 'projects' end) = 'array';
  update public.pending_plans set plan = plan - 'headScope' where plan ->> 'headScope' = v_name;
end
$$;

revoke execute on function public.rename_structure_item(text, uuid, text) from public, anon;
revoke execute on function public.delete_structure_item(text, uuid) from public, anon;
grant execute on function public.rename_structure_item(text, uuid, text) to authenticated;
grant execute on function public.delete_structure_item(text, uuid) to authenticated;
