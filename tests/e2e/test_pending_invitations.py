from conftest import until

PENDING = """
DATA.members.push({id: 'pend1', name: 'Newcomer Nada', email: 'nada@vines.test', club_role: 'Member',
  department_id: null, is_club_admin: false, is_club_owner: false, status: 'Pending invitation',
  faculty: null, study_year: null, avatar_path: null, profile_status: 'Pending'});
DATA.pending_plans = [{member_id: 'pend1', plan: {}, expires_at: new Date(Date.now() + 5 * 86400000).toISOString()}];
"""


def open_pending(page):
    page.click("#adminNav")
    page.wait_for_selector('[data-delete-pending="pend1"]')


def test_admin_can_delete_a_pending_invitation_after_confirming(open_app):
    page = open_app(seed=PENDING)
    open_pending(page)
    page.click('[data-delete-pending="pend1"]')
    modal = page.locator("#modal").inner_text()
    assert "Delete the pending invitation" in modal and "nada@vines.test" in modal
    assert "not a member yet" in modal
    page.click("#confirmRemoveMember")
    until(page, "!window.__DATA.members.some(m => m.id === 'pend1')")
    until(page, "!document.querySelector('[data-delete-pending=\"pend1\"]')")
    assert not page.errors


def test_cancelling_keeps_the_invitation(open_app):
    page = open_app(seed=PENDING)
    open_pending(page)
    page.click('[data-delete-pending="pend1"]')
    page.click("#modal [data-close-modal]")
    assert page.evaluate("window.__DATA.members.some(m => m.id === 'pend1')")
    assert page.locator('[data-delete-pending="pend1"]').count() == 1


def test_only_the_system_admin_sees_delete(open_app):
    page = open_app(seed=PENDING, email="nour@vines.test", uid="m3")
    assert page.locator('[data-delete-pending]').count() == 0
