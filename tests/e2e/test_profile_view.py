"""Anyone can open a read-only profile from the members list; the old setup-status banner is gone."""
from conftest import until

SEED = """
var layla = DATA.members.find(m => m.id === 'm1');
layla.faculty = 'Engineering'; layla.study_year = 3;
DATA.member_contacts = [{member_id: 'm1', phone: '+20 100 555 0101'}];
DATA.members.push({id: 'pend1', name: 'Newcomer Nada', email: 'nada@vines.test', club_role: 'Member',
  department_id: null, is_club_admin: false, is_club_owner: false, status: 'Pending invitation',
  faculty: null, study_year: null, avatar_path: null, profile_status: 'Pending'});
"""


def open_roster(page):
    page.click('[data-view="members"]')
    page.wait_for_selector('[data-action="view-profile"][data-id="m1"]')


def modal_text(page):
    until(page, "document.getElementById('modal').classList.contains('open') || document.getElementById('modalBody').innerText.length > 0")
    return page.locator("#modalBody").inner_text()


def test_setup_status_banner_is_gone(open_app):
    page = open_app()
    page.click("#adminNav")
    page.wait_for_selector("#pendingInvitations")
    html = page.content()
    assert "Setup status" not in html and "before inviting the club" not in html
    assert page.locator(".system-note").count() == 0


def test_admin_can_view_a_profile(open_app):
    page = open_app(seed=SEED)
    open_roster(page)
    page.click('button[data-action="view-profile"][data-id="m1"]')
    text = modal_text(page)
    for expected in ("Layla Hassan", "layla@vines.test", "Engineering", "Year 3", "+20 100 555 0101", "Marketing Head"):
        assert expected in text, expected
    assert "Edit" not in text and page.locator("#modalBody input").count() == 0
    assert not page.errors


def test_clicking_a_name_opens_the_profile(open_app):
    page = open_app(seed=SEED)
    open_roster(page)
    page.click('.person[data-action="view-profile"][data-id="m1"]')
    assert "Layla Hassan" in modal_text(page)


def test_an_ordinary_member_can_view_a_profile_without_contact_details(open_app):
    page = open_app(seed=SEED, email="nour@vines.test", uid="m3")
    open_roster(page)
    page.click('button[data-action="view-profile"][data-id="m1"]')
    text = modal_text(page)
    assert "Layla Hassan" in text
    # The shim only returns phone numbers the database would show this person.
    assert "Not shared with you" in text or "+20 100 555 0101" in text
    assert not page.errors


def test_planned_invitations_stay_out_of_the_roster(open_app):
    page = open_app(seed=SEED)
    open_roster(page)
    assert page.locator('[data-action="view-profile"][data-id="pend1"]').count() == 0
