"""Four roles (President, Vice President, Head, Member) and the "no two people overlap" rules."""
import json
import uuid

import psycopg
import pytest

from test_invitation_activation import activate_as_server, pending, state


def attempt(w, sql, params=None):
    """Run a statement as the owner inside a savepoint; return None on success or the error text."""
    w.conn.execute("savepoint attempt")
    try:
        w.conn.execute(sql, params)
        w.conn.execute("release savepoint attempt")
        return None
    except psycopg.Error as exc:
        w.conn.execute("rollback to savepoint attempt")
        return str(exc).splitlines()[0]


def set_role(w, key, role, status="Active"):
    return attempt(w, "update public.members set club_role=%s, status=%s where id=%s", (role, status, w.members[key]["id"]))


def plan_for(w, member, plan):
    return attempt(
        w,
        "insert into public.pending_plans(member_id, plan) values (%s,%s) "
        "on conflict (member_id) do update set plan = excluded.plan",
        (member["id"], json.dumps(plan)),
    )


def invitee(w, plan=None):
    """A pending member whose plan is saved afterwards (so the saving can be checked)."""
    key = f"inv{uuid.uuid4().hex[:6]}"
    m = w.member(key, status="Pending invitation")
    w.conn.execute(
        "insert into public.invitations(member_id, token_hash, created_by, expires_at) values (%s,%s,%s,now()+interval '1 day')",
        (m["id"], "h" + key, w.members["admin"]["id"]),
    )
    return m


# -- one President, one Vice President -----------------------------------------------------------

def test_there_can_be_only_one_president_and_one_vice_president(club):
    assert set_role(club, "president", "President") is None
    assert "members_one_executive_idx" in set_role(club, "vp", "President")
    assert set_role(club, "vp", "Vice President") is None
    assert "members_one_executive_idx" in set_role(club, "designer", "Vice President")


def test_a_president_and_vice_president_can_coexist_and_alumni_do_not_block_the_post(club):
    assert set_role(club, "president", "President") is None
    assert set_role(club, "vp", "Vice President") is None
    assert set_role(club, "president", "President", status="Alumni") is None
    assert set_role(club, "designer", "President") is None


def test_the_president_position_row_is_unique_too(club):
    # The fixture already gives `president` the President position.
    why = attempt(
        club,
        "insert into public.member_positions(member_id, position_id) select %s, id from public.positions where name='President'",
        (club.members["designer"]["id"],),
    )
    assert why and "There is already a President" in why
    why = attempt(
        club,
        "insert into public.member_positions(member_id, position_id) select %s, id from public.positions where name='Vice President'",
        (club.members["designer"]["id"],),
    )
    assert why and "There is already a Vice President" in why


# -- one head per department and per project -----------------------------------------------------

def test_a_department_or_project_cannot_have_two_heads(club):
    assert attempt(
        club,
        "insert into public.member_positions(member_id, position_id, department_id) select %s, id, %s from public.positions where name='Department Head'",
        (club.members["designer"]["id"], club.dept_video),
    )
    assert attempt(
        club,
        "insert into public.member_positions(member_id, position_id, project_id) select %s, id, %s from public.positions where name='Project Head'",
        (club.members["designer"]["id"], club.proj_film),
    )


def test_one_person_can_head_many_departments_and_projects_even_as_president(club):
    extra_dept = club.dept("Test Extra Dept")
    extra_proj = club.project("Test Extra Project")
    me = club.members["designer"]["id"]
    for dept in (club.dept_other, extra_dept):
        assert attempt(club, "insert into public.member_positions(member_id, position_id, department_id) select %s, id, %s from public.positions where name='Department Head'", (me, dept)) is None
    assert attempt(club, "insert into public.member_positions(member_id, position_id, project_id) select %s, id, %s from public.positions where name='Project Head'", (me, extra_proj)) is None
    club.conn.execute("delete from public.member_positions mp using public.positions p where p.id=mp.position_id and p.name='President'")
    assert attempt(club, "insert into public.member_positions(member_id, position_id) select %s, id from public.positions where name='President'", (me,)) is None


# -- planned invitations follow the same rules ---------------------------------------------------

def test_a_second_president_cannot_be_planned(club):
    why = plan_for(club, invitee(club), {"clubRole": "President"})
    assert why and "There is already a President" in why


def test_two_invitations_cannot_be_planned_for_the_same_post(club):
    club.vacate("Vice President")
    first, second = invitee(club), invitee(club)
    assert plan_for(club, first, {"clubRole": "Vice President"}) is None
    why = plan_for(club, second, {"clubRole": "Vice President"})
    assert why and "already planned as Vice President" in why
    # Re-saving the first plan is not a conflict with itself.
    assert plan_for(club, first, {"clubRole": "Vice President", "departments": []}) is None


def test_a_planned_head_cannot_take_a_department_or_project_that_has_a_head(club):
    why = plan_for(club, invitee(club), {"clubRole": "Head", "departments": ["Test Videography"]})
    assert why and "Test Videography already has a head" in why
    why = plan_for(club, invitee(club), {"clubRole": "Head", "projects": ["Test Film Project"]})
    assert why and "Test Film Project already has a head" in why


def test_two_invitations_cannot_be_planned_as_head_of_the_same_scope(club):
    club.dept("Test Free Dept")
    assert plan_for(club, invitee(club), {"clubRole": "Head", "departments": ["Test Free Dept"]}) is None
    why = plan_for(club, invitee(club), {"clubRole": "Head", "departments": ["Test Free Dept"]})
    assert why and "already planned as head of Test Free Dept" in why


def test_planned_members_may_share_a_department_with_a_head(club):
    club.dept("Test Shared Dept")
    assert plan_for(club, invitee(club), {"clubRole": "Head", "departments": ["Test Shared Dept"]}) is None
    assert plan_for(club, invitee(club), {"clubRole": "Member", "departments": ["Test Shared Dept"], "projects": ["Test Film Project", "Test Other Project"]}) is None


def test_a_planned_member_has_one_department_and_a_head_needs_a_scope(club):
    why = plan_for(club, invitee(club), {"clubRole": "Member", "departments": ["Test Videography", "Test Editing"]})
    assert why and "one department only" in why
    why = plan_for(club, invitee(club), {"clubRole": "Head"})
    assert why and "at least one department or project" in why


# -- accepting an invitation applies the new model -----------------------------------------------

def test_a_head_of_several_departments_and_projects_is_activated_with_all_of_them(club):
    d1, d2 = club.dept("Test Head Dept One"), club.dept("Test Head Dept Two")
    p1 = club.project("Test Head Project One")
    m = pending(club, {"clubRole": "Head", "departments": ["Test Head Dept One", "Test Head Dept Two"], "projects": ["Test Head Project One"]})
    activate_as_server(club, m)
    role, status, positions = state(club, m)
    assert (role, status) == ("Head", "Active")
    assert positions == ["Department Head", "Department Head", "Project Head"]
    for dept in (d1, d2):
        assert club.q1("select head_member_id from public.departments where id=%s", (dept,)) == m["id"]
        assert club.q1("select count(*) from public.member_departments where member_id=%s and department_id=%s", (m["id"], dept)) == 1
    assert club.q1("select project_lead_id from public.projects where id=%s", (p1,)) == m["id"]
    assert club.q1("select count(*) from public.project_assignments where member_id=%s and project_id=%s", (m["id"], p1)) == 1


def test_a_vice_president_can_head_several_departments(club):
    club.vacate("Vice President")
    club.dept("Test VP Dept One")
    club.dept("Test VP Dept Two")
    club.project("Test VP Project")
    m = pending(club, {"clubRole": "Vice President", "departments": ["Test VP Dept One", "Test VP Dept Two"], "projects": ["Test VP Project"]})
    activate_as_server(club, m)
    role, status, positions = state(club, m)
    assert (role, status) == ("Vice President", "Active")
    assert positions == ["Department Head", "Department Head", "Project Head", "Vice President"]


def test_a_member_gets_one_department_and_many_projects_and_leads_nothing(club):
    dept = club.dept("Test Member Dept")
    club.project("Test Member Project A")
    club.project("Test Member Project B")
    m = pending(club, {"clubRole": "Member", "departments": ["Test Member Dept"], "projects": ["Test Member Project A", "Test Member Project B"]})
    activate_as_server(club, m)
    assert state(club, m) == ("Member", "Active", ["Member"])
    assert club.q1("select count(*) from public.member_departments where member_id=%s", (m["id"],)) == 1
    assert club.q1("select count(*) from public.project_assignments where member_id=%s", (m["id"],)) == 2
    assert club.q1("select head_member_id from public.departments where id=%s", (dept,)) is None


def test_activation_refuses_a_post_that_was_taken_while_the_invitation_waited(club):
    dept = club.dept("Test Race Dept")
    m = pending(club, {"clubRole": "Head", "departments": ["Test Race Dept"]})
    club.position("designer", "Department Head", dept=dept)  # someone else became head meanwhile
    with pytest.raises(Exception, match="already has a head"):
        activate_as_server(club, m)
    assert state(club, m)[1] == "Pending invitation"


def test_activation_refuses_a_second_president(club):
    m = pending(club, {})
    # The plan trigger would refuse this plan, so put it in place the way a race would have.
    club.force("update public.pending_plans set plan=%s where member_id=%s", (json.dumps({"clubRole": "President"}), m["id"]))
    with pytest.raises(Exception, match="There is already a President"):
        activate_as_server(club, m)
