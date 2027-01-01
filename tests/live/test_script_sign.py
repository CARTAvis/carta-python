"""Live tests of the sign for scripts, the Stop button and the menu item, with clicks in the browser."""

import re
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from carta.jobs import JobStatus
from carta.util import CartaStoppedByUser

pytestmark = pytest.mark.live


@pytest.fixture
def page(session):
    """The page, as the user sees and uses it."""
    from selenium.webdriver.common.by import By

    driver = session._browser.driver

    class Page:
        def text(self, test_id):
            found = driver.find_elements(By.CSS_SELECTOR, f"[data-testid='{test_id}']")
            return found[0].get_attribute("innerText") if found else None

        def click(self, test_id):
            driver.execute_script("document.querySelector(`[data-testid='${arguments[0]}']`).click()", test_id)
            time.sleep(0.4)

        def run(self, code, *args):
            return driver.execute_script(code, *args)

    yield Page()
    driver.execute_script("app.scripting.connection.allow()")


def test_the_sign_and_its_actions(session, page):
    image = session.open_image("cube.fits")
    session.introduce("Claude")
    image.regions.add_rectangle((20, 20), (5, 5))
    for channel in (1, 2, 3):
        image.set_channel(channel)
    assert page.text("script-connection-button").strip() == "Script working"
    page.click("script-connection-button")
    content = page.text("script-connection-content")
    assert "Claude is connected" in content and "Changed the channel (3 times)" in content
    assert "Added a region" in content and "Opened an image" in content and "Async" not in content
    time.sleep(3.5)
    assert page.text("script-connection-button").strip() == "Script connected"
    session.introduce("")


def test_stop_and_allow(session, page):
    image = session.open_image("cube.fits")
    job = session.animator.start("channel", play_mode="forward", step=1, frame_rate=5)
    page.click("script-connection-button")
    page.click("stop-scripts-button")
    assert not page.run("return app.animatorStore.isAnimationActive")
    channel = page.run("return app.activeFrame.requiredChannel")
    before = page.text("script-connection-actions")
    for request in (lambda: image.set_channel(9), lambda: session.images(), lambda: job.wait(timeout=2)):
        with pytest.raises(CartaStoppedByUser):
            request()
    assert page.run("return app.activeFrame.requiredChannel") == channel
    assert page.text("script-connection-button").strip() == "Scripts stopped"
    assert page.text("script-connection-actions") == before
    log = page.run("return app.logStore.logEntries.map(entry => entry.message)")
    assert len([message for message in log if "after it was stopped" in message]) == 1
    page.click("allow-scripts-button")
    image.set_channel(9)
    assert image.channel == 9 and job.status == JobStatus.CANCELLED


def test_a_stop_during_an_export_gives_the_view_back(session, page):
    session.open_image("cube.fits")
    session.export_png()

    def state():
        return page.run("return [app.isExportingImage, app.imageRatio, app.fullViewWidth, app.activeFrame.zoomLevel]")

    before = state()
    with ThreadPoolExecutor(1) as pool:
        export = pool.submit(session.export_png, width=900, scale=2)
        while not state()[0]:
            time.sleep(0.02)
        page.run("app.scripting.connection.stop()")
        with pytest.raises(CartaStoppedByUser):
            export.result()
    assert state() == before


def test_the_copied_connection(session, page):
    from carta import Session

    code = page.run(
        """
        const copied = [];
        const write = navigator.clipboard?.writeText;
        Object.defineProperty(navigator, "clipboard", {value: {writeText: async text => void copied.push(text)}, configurable: true});
        const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
        return (async () => {
            [...document.querySelectorAll(".root-menu [role=menuitem]")].find(item => item.innerText === "File").click();
            await wait(500);
            const server = [...document.querySelectorAll("[role=menuitem]")].find(item => item.innerText.trim() === "Server");
            server.parentElement.dispatchEvent(new MouseEvent("mouseover", {bubbles: true}));
            server.dispatchEvent(new MouseEvent("mouseover", {bubbles: true}));
            await wait(800);
            const item = document.querySelector("[data-testid=copy-python-connection]");
            const text = item?.innerText;
            item?.click();
            await wait(200);
            return [text, copied[0]];
        })();
        """
    )
    label, text = code
    assert "Copy Python connection" in label and "Anyone who has this text can control this session" in label
    assert re.match(r"from carta import Session\nsession = Session\.interact\(\"http", text)
    names = {}
    exec(text, names)
    assert isinstance(names["session"], Session) and names["session"].session_id == session.session_id
