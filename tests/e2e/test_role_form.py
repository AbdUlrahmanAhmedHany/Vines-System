"""Four roles (President, Vice President, Head, Member) in the member form."""
import json

from conftest import until

PENDING = """
DATA.members.push({id: 'pend1', name: 'Newcomer Nada', email: 'nada@vines.test', club_role: 'Member',
  department_id: null, is_club_admin: false, is_club_owner: false, status: 'Pending invitation',
  faculty: null, study_year: null, avatar_path: null, profile_status: 'Pending'});
DATA.pending_plans = [{member_id: 'pend1', plan: {}, expires_at: new Date(Date.now() + 5 * 86400000).toISOString()}];
"""

# The shim already makes Layla (m1) head of Marketing and Omar (m2) head of Podcasts.
PRESIDENT_SEEDED = PENDING + """
DATA.members.find(m => m.id === 'm3').club_role = 'President';
DATA.member_positions.push({id: 'mpP', member_id: 'm3', position_id: 'pos1', department_id: null, project_id: null, assigned_by: null});
"""


def open_plan(page):
    page.click("#adminNav")
    page.wait_for_selector('[data-edit-pending="pend1"]')
    page.click('[data-edit-pending="pend1"]')
    page.wait_for_selector("#memberForm")


def options(page):
    return page.eval_on_selector_all("#memberPosition option", "els => els.map(e => e.textContent)")


def visible(page, selector):
    return page.locator(selector).is_visible()


def test_there_are_exactly_four_roles(open_app):
    page = open_app(seed=PENDING)
    open_plan(page)
    assert options(page) == ["Member", "Head", "Vice President", "President"]


def test_a_member_sees_one_department_dropdown_and_project_checkboxes(open_app):
    page = open_app(seed=PENDING)
    open_plan(page)
    assert visible(page, "#departmentSingle")
    assert not visible(page, "#departmentMany")
    assert page.locator('input[name="projects"]').count() == 5
    assert page.locator('#departmentSingle option').count() == 9  # "No department" + 8


def test_leaders_see_checkboxes_for_departments_and_projects(open_app):
    page = open_app(seed=PENDING)
    open_plan(page)
    for role in ("Head", "Vice President", "President"):
        page.select_option("#memberPosition", role)
        assert not visible(page, "#departmentSingle")
        assert visible(page, "#departmentMany")
        assert page.locator('input[name="headDepartments"]').count() == 8
        assert page.locator('input[name="projects"]').count() == 5
        assert "head" in page.locator("#projectsLabel").inner_text().lower()


def test_posts_that_already_have_a_head_cannot_be_ticked(open_app):
    page = open_app(seed=PENDING)
    open_plan(page)
    page.select_option("#memberPosition", "Head")
    marketing = page.locator('input[name="headDepartments"][value="Marketing"]')
    podcasts = page.locator('input[name="projects"][value="Podcasts"]')
    assert marketing.is_disabled() and podcasts.is_disabled()
    assert "Layla Hassan" in page.locator('input[name="headDepartments"][value="Marketing"] ~ .holder-note').inner_text()
    assert page.locator('input[name="headDepartments"][value="HR"]').is_enabled()
    # As a plain member those same posts are ordinary choices again.
    page.select_option("#memberPosition", "Member")
    assert page.locator('input[name="projects"][value="Podcasts"]').is_enabled()


def test_a_taken_president_post_cannot_be_chosen(open_app):
    page = open_app(seed=PRESIDENT_SEEDED)
    open_plan(page)
    president = page.locator('#memberPosition option[value="President"]')
    assert president.is_disabled()
    assert "taken by Nour Samir" in president.inner_text()
    assert page.locator('#memberPosition option[value="Vice President"]').is_enabled()


def test_a_head_plan_can_cover_several_departments_and_projects(open_app):
    page = open_app(seed=PENDING)
    open_plan(page)
    page.select_option("#memberPosition", "Head")
    for name in ("HR", "PR"):
        page.check(f'input[name="headDepartments"][value="{name}"]')
    page.check('input[name="projects"][value="Workshops"]')
    page.click("#memberForm .btn.lime")
    until(page, "DATA = window.__DATA, DATA.pending_plans.some(p => p.member_id === 'pend1' && p.plan.clubRole === 'Head')")
    plan = page.evaluate("window.__DATA.pending_plans.find(p => p.member_id === 'pend1').plan")
    assert plan["clubRole"] == "Head"
    assert sorted(plan["departments"]) == ["HR", "PR"]
    assert plan["projects"] == ["Workshops"]
    assert not page.errors


def test_a_member_plan_keeps_one_department_and_many_projects(open_app):
    page = open_app(seed=PENDING)
    open_plan(page)
    page.select_option("#departmentSingle", "PR")
    page.check('input[name="projects"][value="Workshops"]')
    page.check('input[name="projects"][value="Reels"]')
    page.click("#memberForm .btn.lime")
    until(page, "window.__DATA.pending_plans.some(p => p.member_id === 'pend1' && p.plan.clubRole === 'Member' && p.plan.departments.length === 1)")
    plan = page.evaluate("window.__DATA.pending_plans.find(p => p.member_id === 'pend1').plan")
    assert plan["departments"] == ["PR"]
    assert sorted(plan["projects"]) == ["Reels", "Workshops"]


def test_a_head_without_any_scope_is_refused_with_a_message(open_app):
    page = open_app(seed=PENDING)
    open_plan(page)
    page.select_option("#memberPosition", "Head")
    page.click("#memberForm .btn.lime")
    until(page, "document.getElementById('popupText') && document.getElementById('popupText').textContent.includes('at least one department or project')")
    assert page.evaluate("window.__DATA.pending_plans.find(p => p.member_id === 'pend1').plan.clubRole || 'Member'") == "Member"


def test_an_old_style_plan_is_read_in_the_new_form(open_app):
    seed = PENDING + "DATA.pending_plans[0].plan = {clubRole: 'Vice President', extraRole: 'Department Head', headScope: 'HR', departments: [], projects: []};"
    page = open_app(seed=seed)
    open_plan(page)
    assert page.eval_on_selector("#memberPosition", "e => e.value") == "Vice President"
    assert page.locator('input[name="headDepartments"][value="HR"]').is_checked()


def test_editing_a_registered_member_into_a_head_of_several_posts(open_app):
    page = open_app()
    page.click('[data-view="members"]')
    page.wait_for_selector('[data-action="edit-member"][data-id="m3"]')
    page.click('[data-action="edit-member"][data-id="m3"]')
    page.wait_for_selector("#memberForm")
    page.select_option("#memberPosition", "Head")
    page.check('input[name="headDepartments"][value="HR"]')
    page.check('input[name="headDepartments"][value="PR"]')
    page.check('input[name="projects"][value="Workshops"]')
    page.click("#memberForm .btn.lime")
    until(page, "window.__DATA.departments.find(d => d.name === 'HR').head_member_id === 'm3'")
    data = json.loads(page.evaluate("JSON.stringify(window.__DATA)"))
    heads = {d["name"]: d["head_member_id"] for d in data["departments"]}
    assert heads["HR"] == heads["PR"] == "m3"
    assert {p["name"]: p["project_lead_id"] for p in data["projects"]}["Workshops"] == "m3"
    rows = [r for r in data["member_positions"] if r["member_id"] == "m3"]
    assert sorted(r["position_id"] for r in rows) == ["pos3", "pos3", "pos4"]
    assert not page.errors
