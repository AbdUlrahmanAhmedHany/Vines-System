LABELS = "els => els.map(e => e.lastChild.textContent.trim())"


def test_administration_shows_a_project_count_beside_departments(open_app):
    page = open_app()
    page.click("#adminNav")
    page.wait_for_selector("#adminStats .stat")
    assert page.eval_on_selector_all("#adminStats .stat-label", LABELS) == ["Members", "Pending", "Departments", "Projects"]
    values = page.eval_on_selector_all("#adminStats .stat strong", "els => els.map(e => e.textContent)")
    assert values[3] == str(page.evaluate("window.__DATA.projects.length")) == "5"


def test_overview_says_members_not_people(open_app):
    page = open_app()
    page.wait_for_selector("#stats .stat")
    labels = page.eval_on_selector_all("#stats .stat-label", LABELS)
    assert labels[0] == "Members" and "People" not in labels
