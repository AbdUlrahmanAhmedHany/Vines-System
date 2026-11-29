from conftest import until
from test_subtasks_ui import SEED, OMAR, calls, tasks_view


def test_update_form_lets_an_editor_change_the_deadline(open_app):
    page = open_app(seed=SEED)
    tasks_view(page)
    page.click('[data-task-row="mt"] [data-action="add-update"]')
    assert page.locator('#updateForm [name="due"]').input_value() == "2026-12-20"
    page.fill('#updateForm [name="update"]', "Pushed back a week")
    page.fill('#updateForm [name="due"]', "2026-12-27")
    page.click("#updateForm .btn.lime")
    until(page, "window.__DATA.tasks.find(t => t.id === 'mt').due_at.startsWith('2026-12-27')")
    sent = calls(page, "update_task_details")
    assert sent and sent[-1]["p_task"] == "mt" and sent[-1]["p_due"] == "2026-12-27T23:59:00"
    until(page, "document.querySelector('[data-task-row=\"mt\"]').innerText.includes('27')")
    assert not page.errors


def test_update_form_without_a_date_change_sends_no_deadline_call(open_app):
    page = open_app(seed=SEED)
    tasks_view(page)
    page.click('[data-task-row="mt"] [data-action="add-update"]')
    page.fill('#updateForm [name="update"]', "Going well")
    page.click("#updateForm .btn.lime")
    until(page, "window.__DATA.tasks.find(t => t.id === 'mt').progress_update === 'Going well'")
    assert not calls(page, "update_task_details")


def test_members_who_cannot_edit_details_get_no_deadline_field(open_app):
    page = open_app(seed=SEED, email="nour@vines.test", uid="m3")
    tasks_view(page)
    page.click('[data-task-row="t1"] [data-action="add-update"]')
    page.wait_for_selector("#updateForm")
    assert page.locator('#updateForm [name="due"]').count() == 0


def test_page_picks_up_new_tasks_and_members_without_a_reload(open_app):
    page = open_app(seed=SEED)
    tasks_view(page)
    assert "Brand new task" not in page.locator("#taskList").inner_text()
    page.evaluate(
        """() => {
          const D = window.__DATA;
          D.tasks.push(Object.assign({}, D.tasks.find(t => t.id === 't1'), {id: 'fresh', title: 'Brand new task', assignee_id: null, status: 'Unassigned'}));
          D.task_projects.push({task_id: 'fresh', project_id: 'p0'});
          D.members.push(Object.assign({}, D.members[1], {id: 'm99', name: 'Zed Newcomer', email: 'zed@vines.test'}));
        }"""
    )
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    until(page, "document.getElementById('taskList').innerText.includes('Brand new task')")
    page.click('.nav button[data-view="members"]')
    until(page, "document.body.innerText.includes('Zed Newcomer')")
    assert not page.errors


def test_refresh_waits_while_a_form_is_open_then_catches_up(open_app):
    page = open_app(seed=SEED)
    tasks_view(page)
    page.click('[data-task-row="mt"] [data-action="add-update"]')
    page.wait_for_selector("#updateForm")
    page.evaluate(
        """() => { const D = window.__DATA; D.tasks.push(Object.assign({}, D.tasks.find(t => t.id === 't1'), {id: 'late', title: 'Late arrival'})); D.task_projects.push({task_id: 'late', project_id: 'p0'}); }"""
    )
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    page.wait_for_timeout(800)
    assert "Late arrival" not in page.locator("#taskList").inner_text()  # form still open: nothing was reloaded
    page.click("#updateForm [data-close-modal]")
    until(page, "document.getElementById('taskList').innerText.includes('Late arrival')", timeout=8000)


def open_structure(page, view):
    page.click(f'.nav button[data-view="{view}"]')
    page.wait_for_selector("#deptName" if view == "departments" else "#projectName")


def test_adding_a_department_and_a_project_works(open_app):
    page = open_app()
    open_structure(page, "departments")
    page.fill("#deptName", "Test Photography")
    page.click("#addDept")
    until(page, "window.__DATA.departments.some(d => d.name === 'Test Photography')")
    open_structure(page, "projects")
    page.fill("#projectName", "Test Documentary")
    page.click("#addProject")
    until(page, "window.__DATA.projects.some(d => d.name === 'Test Documentary')")
    assert not page.native_dialogs and not page.errors
    assert not page.locator("#popup.open").count()


def test_adding_a_department_still_works_after_data_changed_behind_the_pages_back(open_app):
    """Regression: a reload (live update or after an action) used to leave the page's 'last saved'
    copy behind, so the next save tried to write everyone else's changes too and failed."""
    page = open_app(seed=SEED)
    tasks_view(page)
    page.evaluate(
        """() => {
          const D = window.__DATA;
          D.members.push(Object.assign({}, D.members[1], {id: 'm98', name: 'Added Elsewhere', email: 'else@vines.test'}));
          D.tasks.push(Object.assign({}, D.tasks.find(t => t.id === 'st1'), {id: 'st9', title: 'Made by the database', parent_task_id: 'mt'}));
          D.departments.push({id: 'dx', name: 'Test Elsewhere Dept', description: '', head_member_id: null});
        }"""
    )
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    until(page, "document.body.innerText.includes('Made by the database') || document.getElementById('taskList').innerText.includes('Produce 8 Reels')")
    page.wait_for_timeout(900)
    before = page.evaluate("window.__calls ? window.__calls.length : 0")
    open_structure(page, "departments")
    page.fill("#deptName", "Test Photography")
    page.click("#addDept")
    until(page, "window.__DATA.departments.some(d => d.name === 'Test Photography')")
    page.wait_for_timeout(500)
    assert not page.locator("#popup.open").count(), page.locator("#popup").inner_text()
    written = page.evaluate("(window.__calls || []).slice(%d).filter(c => c[0] !== 'rpc').map(c => c.join(' '))" % before)
    assert not any("tasks" in w or "members" in w for w in written), written
    assert not page.errors


def test_add_department_and_project_always_say_why_nothing_happened(open_app):
    page = open_app()
    open_structure(page, "departments")
    page.click("#addDept")  # empty name
    until(page, "document.getElementById('popup').classList.contains('open')")
    assert "Type a name" in page.locator("#popup").inner_text()
    page.click("#popupOk")
    page.fill("#deptName", "videography")  # exists already (any capitalisation)
    page.click("#addDept")
    until(page, "document.getElementById('popup').classList.contains('open')")
    assert "already exists" in page.locator("#popup").inner_text()
    page.click("#popupOk")
    open_structure(page, "projects")
    page.click("#addProject")
    until(page, "document.getElementById('popup').classList.contains('open')")
    assert "Type a name" in page.locator("#popup").inner_text()
