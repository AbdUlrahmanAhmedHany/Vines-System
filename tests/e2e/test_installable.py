from conftest import until


def test_page_declares_a_manifest_and_the_service_worker_activates(open_app):
    page = open_app()
    assert page.locator('link[rel="manifest"]').get_attribute("href") == "/manifest.webmanifest"
    registered = page.evaluate("navigator.serviceWorker.getRegistration().then(r => !!r)")
    for _ in range(40):
        if registered:
            break
        page.wait_for_timeout(250)
        registered = page.evaluate("navigator.serviceWorker.getRegistration().then(r => !!r)")
    assert registered
    state = None
    for _ in range(40):
        state = page.evaluate("navigator.serviceWorker.getRegistration().then(r => r && r.active && r.active.state)")
        if state == "activated":
            break
        page.wait_for_timeout(250)
    assert state == "activated"
    assert not page.errors


def test_install_button_follows_the_browsers_install_offer(open_app):
    page = open_app()
    assert page.locator("#installBtn").is_hidden()  # nothing to install until the browser offers it
    page.evaluate(
        """() => {
          const e = new Event('beforeinstallprompt', {cancelable: true});
          e.prompt = () => { window.__prompted = true; };
          e.userChoice = Promise.resolve({outcome: 'accepted'});
          window.dispatchEvent(e);
        }"""
    )
    until(page, "!document.getElementById('installBtn').classList.contains('hidden')")
    page.click("#installBtn")
    until(page, "window.__prompted === true")
    until(page, "document.getElementById('installBtn').classList.contains('hidden')")


def test_offline_navigation_shows_the_offline_page(open_app, browser, base_url):
    page = open_app()
    for _ in range(60):
        if page.evaluate("navigator.serviceWorker.getRegistration().then(r => !!(r && r.active && r.active.state === 'activated'))"):
            break
        page.wait_for_timeout(250)
    page.reload()  # now controlled by the worker
    page.wait_for_selector("#appShell:not(.hidden)")
    page.context.set_offline(True)
    page.goto(base_url + "/")
    assert "You are offline" in page.locator("body").inner_text()
    page.context.set_offline(False)


def offer_install(page):
    page.evaluate(
        """() => {
          const e = new Event('beforeinstallprompt', {cancelable: true});
          e.prompt = () => { window.__prompted = true; };
          e.userChoice = Promise.resolve({outcome: 'accepted'});
          window.dispatchEvent(e);
        }"""
    )


def test_install_banner_appears_by_itself_and_installs(open_app):
    page = open_app()
    assert page.locator("#installBanner").is_hidden()
    offer_install(page)
    until(page, "!document.getElementById('installBanner').classList.contains('hidden')", timeout=6000)
    page.click("#installBannerGo")
    until(page, "window.__prompted === true")
    assert page.locator("#installBanner").is_hidden()


def test_not_now_hides_the_banner_and_it_stays_away(open_app):
    page = open_app()
    offer_install(page)
    until(page, "!document.getElementById('installBanner').classList.contains('hidden')", timeout=6000)
    page.click("#installBannerLater")
    assert page.locator("#installBanner").is_hidden()
    page.reload()
    page.wait_for_selector("#appShell:not(.hidden)")
    offer_install(page)
    page.wait_for_timeout(2200)
    assert page.locator("#installBanner").is_hidden()
    assert page.locator("#installBtn").is_visible()  # the top-bar button is still there
