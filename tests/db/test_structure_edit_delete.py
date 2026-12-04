"""Renaming and deleting departments and projects (system admin only, atomic)."""
import json


def call(w, who, fn, *args):
    return w.try_sql(who, f"select public.{fn}(%s, %s, %s)" if fn == "rename_structure_item" else f"select public.{fn}(%s, %s)", args)


def rename(w, who, kind, ident, name):
    return call(w, who, "rename_structure_item", kind, ident, name)


def delete(w, who, kind, ident):
    return call(w, who, "delete_structure_item", kind, ident)


def test_only_the_system_admin_can_rename_or_delete(club):
    for who in ("president", "vp", "videohead", "filmhead", "outsider"):
        ok, why = rename(club, who, "department", club.dept_video, "Sneaky")
        assert not ok and "Only the system admin" in why, who
        ok, why = delete(club, who, "project", club.proj_film)
        assert not ok and "Only the system admin" in why, who
    assert club.q1("select name from public.departments where id=%s", (club.dept_video,)) == "Test Videography"


def test_admin_renames_a_department_and_a_project(club):
    assert rename(club, "admin", "department", club.dept_video, "  Film Crew ")[0]
    assert rename(club, "admin", "project", club.proj_film, "Feature Film")[0]
    assert club.q1("select name from public.departments where id=%s", (club.dept_video,)) == "Film Crew"
    assert club.q1("select name from public.projects where id=%s", (club.proj_film,)) == "Feature Film"


def test_rename_refuses_empty_long_and_duplicate_names(club):
    assert "Type a name" in rename(club, "admin", "department", club.dept_video, "   ")[1]
    assert "under 80" in rename(club, "admin", "project", club.proj_film, "x" * 81)[1]
    ok, why = rename(club, "admin", "department", club.dept_video, "test videography ".strip().lower())
    assert ok  # same department, different case is just a re-spelling
    ok, why = rename(club, "admin", "department", club.dept_video, "TEST MARKETING")
    assert not ok and "already exists" in why
    ok, why = rename(club, "admin", "project", club.proj_film, "test other project")
    assert not ok and "already exists" in why


def test_rename_updates_waiting_invitation_plans(club):
    m = club.member("waiting", status="Pending invitation")
    plan = {"clubRole": "Member", "departments": ["Test Videography"], "projects": ["Test Film Project", "Test Other Project"]}
    club.conn.execute("insert into public.pending_plans(member_id, plan) values (%s,%s)", (m["id"], json.dumps(plan)))
    assert rename(club, "admin", "department", club.dept_video, "Film Crew")[0]
    assert rename(club, "admin", "project", club.proj_film, "Feature Film")[0]
    stored = club.q1("select plan from public.pending_plans where member_id=%s", (m["id"],))
    assert stored["departments"] == ["Film Crew"]
    assert stored["projects"] == ["Feature Film", "Test Other Project"]


def test_deleting_a_department_clears_members_head_posts_tasks_links_and_plans(club):
    d = club.dept("Doomed Dept")
    member = club.member("doomedmember")
    club.in_dept("doomedmember", d)
    club.position("videohead", "Department Head", dept=d)
    club.conn.execute("update public.departments set head_member_id=%s where id=%s", (club.members["videohead"]["id"], d))
    task = club.task("Cut the trailer", task_type="Department task", departments=[d])
    waiting = club.member("waiting2", status="Pending invitation")
    club.conn.execute("insert into public.pending_plans(member_id, plan) values (%s,%s)", (waiting["id"], json.dumps({"clubRole": "Member", "departments": ["Doomed Dept"]})))

    ok, why = delete(club, "admin", "department", d)
    assert ok, why

    assert club.q1("select count(*) from public.departments where id=%s", (d,)) == 0
    assert club.q1("select count(*) from public.member_departments where department_id=%s", (d,)) == 0
    assert club.q1("select count(*) from public.member_positions where department_id=%s", (d,)) == 0
    assert club.q1("select count(*) from public.task_departments where department_id=%s", (d,)) == 0
    # The task itself is kept.
    assert club.q1("select count(*) from public.tasks where id=%s", (task,)) == 1
    assert club.q1("select plan->'departments' from public.pending_plans where member_id=%s", (waiting["id"],)) == []
    # Other departments are untouched.
    assert club.q1("select count(*) from public.departments where id=%s", (club.dept_video,)) == 1


def test_deleting_a_project_clears_assignments_lead_post_and_task_links(club):
    p = club.project("Doomed Project")
    club.in_project("designer", p)
    club.position("filmhead", "Project Head", project=p)
    task = club.task("Shoot the pilot", projects=[p])
    waiting = club.member("waiting3", status="Pending invitation")
    club.conn.execute("insert into public.pending_plans(member_id, plan) values (%s,%s)", (waiting["id"], json.dumps({"clubRole": "Member", "projects": ["Doomed Project", "Test Film Project"]})))

    ok, why = delete(club, "admin", "project", p)
    assert ok, why

    assert club.q1("select count(*) from public.projects where id=%s", (p,)) == 0
    assert club.q1("select count(*) from public.project_assignments where project_id=%s", (p,)) == 0
    assert club.q1("select count(*) from public.member_positions where project_id=%s", (p,)) == 0
    assert club.q1("select count(*) from public.task_projects where project_id=%s", (p,)) == 0
    assert club.q1("select count(*) from public.tasks where id=%s", (task,)) == 1
    assert club.q1("select plan->'projects' from public.pending_plans where member_id=%s", (waiting["id"],)) == ["Test Film Project"]


def test_deleting_something_already_gone_says_so(club):
    d = club.dept("Brief Dept")
    assert delete(club, "admin", "department", d)[0]
    ok, why = delete(club, "admin", "department", d)
    assert not ok and "no longer exists" in why
    assert "Unknown kind" in delete(club, "admin", "team", d)[1]


def test_a_task_scoped_only_to_the_deleted_one_becomes_club_wide_and_others_move_on(club):
    d, d2 = club.dept("Gone Dept"), club.dept("Stays Dept")
    only = club.task("Only here", task_type="Department task", departments=[d])
    shared = club.task("Shared", task_type="Department task", departments=[d, d2])
    on_project = club.task("Also a project", task_type="Department task", departments=[d])
    club.conn.execute("insert into public.task_projects(task_id, project_id) values (%s,%s)", (on_project, club.proj_film))
    assert delete(club, "admin", "department", d)[0]
    kinds = {t: club.conn.execute("select task_type, department_id, project_id from public.tasks where id=%s", (t,)).fetchone() for t in (only, shared, on_project)}
    assert kinds[only] == ("Club-wide", None, None)
    assert kinds[shared] == ("Department task", d2, None)
    assert kinds[on_project] == ("Project task", None, club.proj_film)


def test_deleting_a_project_moves_tasks_the_same_way(club):
    p, p2 = club.project("Gone Project"), club.project("Stays Project")
    only = club.task("Only here", projects=[p])
    shared = club.task("Shared", projects=[p, p2])
    assert delete(club, "admin", "project", p)[0]
    assert club.conn.execute("select task_type, project_id from public.tasks where id=%s", (only,)).fetchone() == ("Club-wide", None)
    assert club.conn.execute("select task_type, project_id from public.tasks where id=%s", (shared,)).fetchone() == ("Project task", p2)


def test_a_head_who_loses_their_only_post_becomes_a_member_again_but_keeps_other_posts(club):
    d1, d2, pr = club.dept("Solo Dept"), club.dept("Twin Dept"), club.project("Twin Project")
    solo, twin = club.member("solohead"), club.member("twinhead")
    club.position("solohead", "Department Head", dept=d1)
    club.position("twinhead", "Department Head", dept=d2)
    club.position("twinhead", "Project Head", project=pr)
    club.conn.execute("update public.members set club_role='Head' where id in (%s,%s)", (solo["id"], twin["id"]))
    assert delete(club, "admin", "department", d1)[0]
    assert delete(club, "admin", "project", pr)[0]
    assert club.q1("select club_role from public.members where id=%s", (solo["id"],)) == "Member"
    assert club.q1("select club_role from public.members where id=%s", (twin["id"],)) == "Head"
