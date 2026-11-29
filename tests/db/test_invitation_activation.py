"""Accepting an invitation applies the role the admin planned (President, VP, heads...), as the server does."""
import json
import uuid

import pytest


def pending(w, plan, key=None):
    key = key or f"invitee{uuid.uuid4().hex[:6]}"
    member = w.member(key, status="Pending invitation")
    w.conn.execute(
        "insert into public.invitations(member_id, token_hash, created_by, expires_at) values (%s,%s,%s,now()+interval '1 day')",
        (member["id"], "h" + key, w.members["admin"]["id"]),
    )
    w.conn.execute(
        "insert into public.pending_plans(member_id, plan) values (%s,%s) on conflict (member_id) do update set plan = excluded.plan",
        (member["id"], json.dumps(plan)),
    )
    return member


def activate_as_server(w, member):
    """The server calls this with the service key: a service_role JWT, not a signed-in member."""
    w.conn.execute("select set_config('request.jwt.claims', %s, true)", (json.dumps({"role": "service_role"}),))
    w.conn.execute("set local role service_role")
    w.conn.execute("savepoint activation")
    try:
        w.conn.execute("select public.activate_pending_member(%s)", (member["id"],))
        w.conn.execute("release savepoint activation")
    except Exception:
        w.conn.execute("rollback to savepoint activation")
        raise
    finally:
        w.conn.execute("reset role")
        w.conn.execute("select set_config('request.jwt.claims', '', true)")


def state(w, member):
    row = w.conn.execute("select club_role, status from public.members where id=%s", (member["id"],)).fetchone()
    positions = [
        r[0]
        for r in w.conn.execute(
            "select p.name from public.member_positions mp join public.positions p on p.id=mp.position_id where mp.member_id=%s order by 1",
            (member["id"],),
        ).fetchall()
    ]
    return row[0], row[1], positions


@pytest.mark.parametrize(
    "plan, role, positions",
    [
        ({}, "Member", ["Member"]),
        ({"clubRole": "President"}, "President", ["President"]),
        ({"clubRole": "Vice President"}, "Vice President", ["Vice President"]),
    ],
)
def test_planned_global_roles_are_applied(club, plan, role, positions):
    club.vacate("President")
    club.vacate("Vice President")
    invitee = pending(club, plan)
    activate_as_server(club, invitee)
    assert state(club, invitee) == (role, "Active", positions)
    assert club.q1("select count(*) from public.pending_plans where member_id=%s", (invitee["id"],)) == 0


def test_a_planned_department_head_becomes_head_of_that_department(club):
    dept = club.dept("Test Planned Dept")
    invitee = pending(club, {"clubRole": "Department Head", "headScope": "Test Planned Dept"})
    activate_as_server(club, invitee)
    assert state(club, invitee) == ("Head", "Active", ["Department Head"])
    assert club.q1("select head_member_id from public.departments where id=%s", (dept,)) == invitee["id"]
    assert club.q1("select count(*) from public.member_departments where member_id=%s and department_id=%s", (invitee["id"], dept)) == 1


def test_a_planned_project_head_leads_that_project(club):
    proj = club.project("Test Planned Project")
    invitee = pending(club, {"clubRole": "Project Head", "headScope": "Test Planned Project"})
    activate_as_server(club, invitee)
    assert state(club, invitee) == ("Head", "Active", ["Project Head"])
    assert club.q1("select project_lead_id from public.projects where id=%s", (proj,)) == invitee["id"]


def test_president_or_vp_can_also_be_a_head_and_join_planned_departments_and_projects(club):
    club.vacate("Vice President")
    dept = club.dept("Test Second Dept")
    club.dept("Test Joined Dept")
    club.project("Test Joined Project")
    invitee = pending(
        club,
        {"clubRole": "Vice President", "extraRole": "Department Head", "headScope": "Test Second Dept",
         "departments": ["Test Joined Dept"], "projects": ["Test Joined Project"]},
    )
    activate_as_server(club, invitee)
    role, status, positions = state(club, invitee)
    assert (role, status) == ("Vice President", "Active")
    # Departments and projects planned for a Vice President are the ones they head.
    assert positions == ["Department Head", "Department Head", "Project Head", "Vice President"]
    assert club.q1("select head_member_id from public.departments where id=%s", (dept,)) == invitee["id"]
    assert club.q1("select count(*) from public.member_departments where member_id=%s", (invitee["id"],)) == 2
    assert club.q1("select count(*) from public.project_assignments where member_id=%s", (invitee["id"],)) == 1


def test_activation_only_works_for_pending_invitations(club):
    active = club.member("alreadyactive")
    with pytest.raises(Exception, match="No pending member"):
        activate_as_server(club, active)


# -- the guard is not loosened ---------------------------------------------------------------------

def test_signed_in_members_still_cannot_change_roles(club):
    for who in ("designer", "president"):
        ok, why = club.try_sql(who, "update public.members set club_role='President' where email=%s", (f"{who}@vines.test",))
        assert not ok, who
    assert club.try_sql("designer", "update public.members set is_club_admin=true where email='designer@vines.test'")[0] is False


def test_the_exception_covers_only_the_member_being_activated(club):
    """While one invitation is being activated, nobody else's role (or a system-admin flag) can change."""
    club.vacate("President")
    invitee = pending(club, {"clubRole": "President"})
    other = pending(club, {})
    club.conn.execute("select set_config('request.jwt.claims', %s, true)", (json.dumps({"role": "service_role"}),))
    club.conn.execute("set local role service_role")
    club.conn.execute("select set_config('app.activating_member', %s, true)", (str(invitee["id"]),))
    try:
        club.conn.execute("savepoint s1")
        with pytest.raises(Exception, match="Only the Club Admin"):
            club.conn.execute("update public.members set club_role='President' where id=%s", (other["id"],))
        club.conn.execute("rollback to savepoint s1")
        club.conn.execute("savepoint s2")
        with pytest.raises(Exception, match="Only the club owner"):
            club.conn.execute("update public.members set is_club_admin=true where id=%s", (invitee["id"],))
        club.conn.execute("rollback to savepoint s2")
    finally:
        club.conn.execute("reset role")
        club.conn.execute("select set_config('request.jwt.claims', '', true)")


def test_an_active_member_cannot_be_promoted_through_the_activation_flag(club):
    active = club.member("promotee")
    club.conn.execute("select set_config('request.jwt.claims', %s, true)", (json.dumps({"role": "service_role"}),))
    club.conn.execute("set local role service_role")
    club.conn.execute("select set_config('app.activating_member', %s, true)", (str(active["id"]),))
    club.conn.execute("savepoint promote")
    try:
        with pytest.raises(Exception, match="Only the Club Admin"):
            club.conn.execute("update public.members set club_role='President' where id=%s", (active["id"],))
        club.conn.execute("rollback to savepoint promote")
    finally:
        club.conn.execute("reset role")
        club.conn.execute("select set_config('request.jwt.claims', '', true)")
