"""Rename and delete departments and projects from their detail panel (system admin only)."""
from conftest import until


def open_item(page, view, kind, name):
    page.click(f'[data-view="{view}"]')
    page.wait_for_selector(f'.row.clickable[data-kind="{kind}"][data-name="{name}"]')
    page.click(f'.row.clickable[data-kind="{kind}"][data-name="{name}"]')
    page.wait_for_selector('[data-action="rename-structure"]')


def names(page, key):
    return page.evaluate(f"window.__DATA.{key}.map(x => x.name)")


def test_admin_renames_a_department(open_app):
    page = open_app()
    open_item(page, "departments", "dept", "Marketing")
    page.click('[data-action="rename-structure"]')
    page.fill('#renameStructureForm input[name="name"]', "Growth & Marketing")
    page.click("#renameStructureForm .btn.lime")
    until(page, "window.__DATA.departments.some(d => d.name === 'Growth & Marketing')")
    page.wait_for_selector('.row.clickable[data-kind="dept"][data-name="Growth & Marketing"]')
    assert "Marketing" not in names(page, "departments")
    assert page.locator("#structureDetailBody h3").inner_text() == "Growth & Marketing"
    assert not page.errors


def test_admin_renames_a_project(open_app):
    page = open_app()
    open_item(page, "projects", "project", "Podcasts")
    page.click('[data-action="rename-structure"]')
    page.fill('#renameStructureForm input[name="name"]', "Audio Shows")
    page.click("#renameStructureForm .btn.lime")
    until(page, "window.__DATA.projects.some(p => p.name === 'Audio Shows')")
    page.wait_for_selector('.row.clickable[data-kind="project"][data-name="Audio Shows"]')


def test_a_duplicate_name_is_refused_inside_the_dialog(open_app):
    page = open_app()
    open_item(page, "departments", "dept", "Marketing")
    page.click('[data-action="rename-structure"]')
    page.fill('#renameStructureForm input[name="name"]', "hr")
    page.click("#renameStructureForm .btn.lime")
    page.wait_for_selector("#renameStructureError:not([hidden])")
    assert "already exists" in page.locator("#renameStructureError").inner_text()
    assert "Marketing" in names(page, "departments")


def test_deleting_a_department_asks_first_and_then_removes_it(open_app):
    page = open_app()
    open_item(page, "departments", "dept", "Marketing")
    page.click('[data-action="delete-structure"]')
    page.wait_for_selector("#confirmDeleteStructure")
    text = page.locator("#modalBody").inner_text()
    assert "Marketing" in text and "cannot be undone" in text and "no longer its head" in text
    # Cancelling changes nothing.
    page.click("#modalBody [data-close-modal]")
    assert "Marketing" in names(page, "departments")
    page.click('[data-action="delete-structure"]')
    page.click("#confirmDeleteStructure")
    until(page, "!window.__DATA.departments.some(d => d.name === 'Marketing')")
    page.wait_for_selector('.row.clickable[data-kind="dept"][data-name="Marketing"]', state="detached")
    assert page.locator("#structureDetail").is_hidden()
    assert not page.errors


def test_deleting_a_project_removes_it(open_app):
    page = open_app()
    open_item(page, "projects", "project", "Podcasts")
    page.click('[data-action="delete-structure"]')
    page.click("#confirmDeleteStructure")
    until(page, "!window.__DATA.projects.some(p => p.name === 'Podcasts')")
    page.wait_for_selector('.row.clickable[data-kind="project"][data-name="Podcasts"]', state="detached")


def test_a_failed_delete_shows_the_reason_and_keeps_the_item(open_app):
    page = open_app(seed="window.__RPC_FAIL = {delete_structure_item: 'Only the system admin can delete a department.'};")
    open_item(page, "departments", "dept", "Marketing")
    page.click('[data-action="delete-structure"]')
    page.click("#confirmDeleteStructure")
    page.wait_for_selector("#deleteStructureError:not([hidden])")
    assert "Only the system admin" in page.locator("#deleteStructureError").inner_text()
    assert "Marketing" in names(page, "departments")


def test_only_the_system_admin_sees_the_buttons(open_app):
    page = open_app(email="nour@vines.test", uid="m3", positions=("pos1",))
    page.click('[data-view="departments"]')
    page.wait_for_selector('.row.clickable[data-kind="dept"]')
    page.click('.row.clickable[data-kind="dept"]')
    page.wait_for_selector("#structureDetailBody h3")
    assert page.locator('[data-action="rename-structure"], [data-action="delete-structure"]').count() == 0
