-- Four club roles (President, Vice President, Head, Member) and "no two people overlap" rules.
--
--   * One President and one Vice President at a time (Alumni do not count).
--   * One head per department and one head per project.
--   * A President, Vice President or Head can head any number of departments and projects.
--   * A planned (not yet accepted) invitation follows the same rules, so two invitations cannot be
--     planned for the same post either. A planned Member has at most one department.
--
-- Authority still comes from member_positions exactly as before: President / Vice President rows
-- (no scope) plus one 'Department Head' or 'Project Head' row per department or project headed.
-- 'Head' is the club_role label for anyone who heads at least one department or project.
-- Safe to run more than once.

-- 1. Old two-kind head labels become the single 'Head' role (the check constraint already allows both).
update public.members set club_role = 'Head' where club_role in ('Department head', 'Project lead');

-- 2. Uniqueness.
create unique index if not exists members_one_executive_idx
  on public.members (club_role)
  where club_role in ('President', 'Vice President') and status <> 'Alumni';

create unique index if not exists member_positions_one_head_per_department
  on public.member_positions (department_id) where department_id is not null;

create unique index if not exists member_positions_one_head_per_project
  on public.member_positions (project_id) where project_id is not null;

-- The President / Vice President post also lives in member_positions, so guard it there too.
create or replace function app_private.one_executive_per_post()
returns trigger language plpgsql security definer set search_path = '' as $$
declare v_name text; v_other text;
begin
  select p.name into v_name from public.positions p where p.id = new.position_id;
  if v_name in ('President', 'Vice President') then
    select m.name into v_other
      from public.member_positions mp join public.members m on m.id = mp.member_id
     where mp.position_id = new.position_id and mp.member_id <> new.member_id and m.status <> 'Alumni'
     limit 1;
    if found then
      raise exception 'There is already a % (%). Change their position first.', v_name, v_other;
    end if;
  end if;
  return new;
end
$$;
drop trigger if exists one_executive_per_post on public.member_positions;
create trigger one_executive_per_post before insert or update on public.member_positions
  for each row execute function app_private.one_executive_per_post();

-- 3. Planned invitations follow the same rules.
create or replace function app_private.validate_pending_plan()
returns trigger language plpgsql security definer set search_path = '' as $$
declare
  r text; extra text; scope text; d text[]; p text[]; item text; holder text;
begin
  r := coalesce(nullif(new.plan->>'clubRole', ''), 'Member');
  extra := coalesce(new.plan->>'extraRole', '');
  scope := coalesce(new.plan->>'headScope', '');
  d := array(select jsonb_array_elements_text(coalesce(new.plan->'departments', '[]'::jsonb)));
  p := array(select jsonb_array_elements_text(coalesce(new.plan->'projects', '[]'::jsonb)));
  -- Plans saved before the four-role model.
  if scope <> '' then
    if r = 'Department Head' or extra = 'Department Head' then d := d || scope; end if;
    if r = 'Project Head' or extra = 'Project Head' then p := p || scope; end if;
  end if;
  if r in ('Department Head', 'Project Head') then r := 'Head'; end if;
  if r not in ('Member', 'Head', 'Vice President', 'President') then r := 'Member'; end if;

  if r = 'Member' then
    if cardinality(array(select distinct unnest(d))) > 1 then
      raise exception 'A member belongs to one department only. Choose a single department.';
    end if;
    return new;
  end if;

  if r = 'Head' and cardinality(d) + cardinality(p) = 0 then
    raise exception 'A head needs at least one department or project to head.';
  end if;

  if r in ('President', 'Vice President') then
    select m.name into holder from public.members m
     where m.status <> 'Alumni' and m.id <> new.member_id
       and (m.club_role = r or exists (
         select 1 from public.member_positions mp join public.positions p on p.id = mp.position_id
          where mp.member_id = m.id and p.name = r))
     limit 1;
    if found then
      raise exception 'There is already a % (%). Change their position first.', r, holder;
    end if;
    select m.name into holder from public.pending_plans pp join public.members m on m.id = pp.member_id
     where pp.member_id <> new.member_id and coalesce(nullif(pp.plan->>'clubRole', ''), 'Member') = r limit 1;
    if found then
      raise exception 'The invitation for % is already planned as %.', holder, r;
    end if;
  end if;

  for item in select distinct unnest(d) loop
    select m.name into holder
      from public.departments dd
      join public.members m on m.id = coalesce(dd.head_member_id,
        (select mp.member_id from public.member_positions mp where mp.department_id = dd.id limit 1))
     where dd.name = item and m.id <> new.member_id limit 1;
    if found then raise exception '% already has a head (%).', item, holder; end if;
    select m.name into holder from public.pending_plans pp join public.members m on m.id = pp.member_id
     where pp.member_id <> new.member_id
       and coalesce(nullif(pp.plan->>'clubRole', ''), 'Member') <> 'Member'
       and (pp.plan->'departments') ? item limit 1;
    if found then raise exception '% is already planned as head of % in another invitation.', holder, item; end if;
  end loop;

  for item in select distinct unnest(p) loop
    select m.name into holder
      from public.projects pr
      join public.members m on m.id = coalesce(pr.project_lead_id,
        (select mp.member_id from public.member_positions mp where mp.project_id = pr.id limit 1))
     where pr.name = item and m.id <> new.member_id limit 1;
    if found then raise exception '% already has a head (%).', item, holder; end if;
    select m.name into holder from public.pending_plans pp join public.members m on m.id = pp.member_id
     where pp.member_id <> new.member_id
       and coalesce(nullif(pp.plan->>'clubRole', ''), 'Member') <> 'Member'
       and (pp.plan->'projects') ? item limit 1;
    if found then raise exception '% is already planned as head of % in another invitation.', holder, item; end if;
  end loop;
  return new;
end
$$;
drop trigger if exists validate_pending_plan on public.pending_plans;
create trigger validate_pending_plan before insert or update on public.pending_plans
  for each row execute function app_private.validate_pending_plan();

-- 4. Activation applies the plan: President / Vice President / Head can head several departments and projects.
create or replace function public.activate_pending_member(p_member_id uuid) returns void
language plpgsql security definer set search_path = '' as $$
declare
  pl jsonb; prim text; extra text; scope text; admin_id uuid; role_db text; holder text;
  depts text[]; projs text[]; item text; dept_id uuid; proj_id uuid; pos_id uuid;
begin
  perform 1 from public.members where id = p_member_id and status = 'Pending invitation' for update;
  if not found then raise exception 'No pending member with this id'; end if;
  -- Tells the role guard which single member this transaction is activating.
  perform set_config('app.activating_member', p_member_id::text, true);

  select plan into pl from public.pending_plans where member_id = p_member_id;
  pl := coalesce(pl, '{}'::jsonb);
  prim := coalesce(nullif(pl->>'clubRole', ''), 'Member');
  extra := coalesce(pl->>'extraRole', '');
  scope := coalesce(pl->>'headScope', '');
  depts := array(select distinct jsonb_array_elements_text(coalesce(pl->'departments', '[]'::jsonb)));
  projs := array(select distinct jsonb_array_elements_text(coalesce(pl->'projects', '[]'::jsonb)));
  if scope <> '' then
    if prim = 'Department Head' or extra = 'Department Head' then depts := depts || scope; end if;
    if prim = 'Project Head' or extra = 'Project Head' then projs := projs || scope; end if;
  end if;
  role_db := case
    when prim in ('Head', 'Department Head', 'Project Head') then 'Head'
    when prim in ('President', 'Vice President') then prim
    else 'Member' end;

  select created_by into admin_id from public.invitations
    where member_id = p_member_id order by created_at desc limit 1;
  if admin_id is null then
    select id into admin_id from public.members where is_club_admin order by created_at limit 1;
  end if;

  if role_db in ('President', 'Vice President') then
    select m.name into holder from public.members m
     where m.status <> 'Alumni' and m.id <> p_member_id
       and (m.club_role = role_db or exists (
         select 1 from public.member_positions mp join public.positions p on p.id = mp.position_id
          where mp.member_id = m.id and p.name = role_db))
     limit 1;
    if found then raise exception 'There is already a % (%). Change their position first.', role_db, holder; end if;
  end if;

  -- Role first, so everything that follows is recorded for the right kind of person.
  update public.members set club_role = role_db where id = p_member_id;

  -- President, Vice President and plain Member each have an unscoped position row; heads get scoped rows below.
  if role_db <> 'Head' then
    select id into pos_id from public.positions where name = role_db;
    if pos_id is not null then
      insert into public.member_positions (member_id, position_id, assigned_by)
        values (p_member_id, pos_id, admin_id) on conflict do nothing;
    end if;
  end if;

  -- A plain member has one department; leaders head every department and project they hold.
  if role_db = 'Member' and cardinality(depts) > 1 then depts := depts[1:1]; end if;

  select id into pos_id from public.positions where name = 'Department Head';
  foreach item in array depts loop
    select id into dept_id from public.departments where name = item;
    continue when dept_id is null;
    if role_db <> 'Member' then
      select m.name into holder from public.member_positions mp join public.members m on m.id = mp.member_id
       where mp.department_id = dept_id and mp.member_id <> p_member_id limit 1;
      if found then raise exception '% already has a head (%).', item, holder; end if;
      update public.departments set head_member_id = p_member_id where id = dept_id;
      if pos_id is not null then
        insert into public.member_positions (member_id, position_id, department_id, assigned_by)
          values (p_member_id, pos_id, dept_id, admin_id) on conflict do nothing;
      end if;
    end if;
    insert into public.member_departments (member_id, department_id, assigned_by)
      values (p_member_id, dept_id, admin_id) on conflict do nothing;
  end loop;

  select id into pos_id from public.positions where name = 'Project Head';
  foreach item in array projs loop
    select id into proj_id from public.projects where name = item;
    continue when proj_id is null;
    if role_db <> 'Member' then
      select m.name into holder from public.member_positions mp join public.members m on m.id = mp.member_id
       where mp.project_id = proj_id and mp.member_id <> p_member_id limit 1;
      if found then raise exception '% already has a head (%).', item, holder; end if;
      update public.projects set project_lead_id = p_member_id where id = proj_id;
      if pos_id is not null then
        insert into public.member_positions (member_id, position_id, project_id, assigned_by)
          values (p_member_id, pos_id, proj_id, admin_id) on conflict do nothing;
      end if;
    end if;
    insert into public.project_assignments (member_id, project_id, allocated_by, status, role_on_project)
      values (p_member_id, proj_id, admin_id, 'Active', 'Core') on conflict do nothing;
  end loop;

  update public.members set status = 'Active' where id = p_member_id;
  delete from public.pending_plans where member_id = p_member_id;
  perform set_config('app.activating_member', '', true);
end $$;
revoke execute on function public.activate_pending_member(uuid) from public, anon, authenticated;
grant execute on function public.activate_pending_member(uuid) to service_role;
