"""Check the generated UI on a local file with all network traffic denied."""
import os
import subprocess
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parents[1]
subprocess.run([sys.executable, str(root / "scripts/public_demo.py")], check=True)
with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.environ.get("CHROMIUM"))
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    blocked, errors = [], []
    def deny(route):
        blocked.append(route.request.url)
        route.abort()
    page.route("https://**/*", deny)
    page.route("http://**/*", deny)
    page.on("websocket", lambda ws: blocked.append(ws.url))
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto((root / "docs/index.html").as_uri())
    page.get_by_text("Review the experiment").click()
    assert "Fictional markets" in page.locator("header").inner_text()
    assert page.locator("details[open]").count()==1
    page.get_by_text("First validation", exact=True).click()
    assert page.locator("details[open]").count()==2
    assert "High costs" in page.locator("main").inner_text()
    page.set_viewport_size({"width": 360, "height": 780})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.go_back()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.set_viewport_size({"width": 1440, "height": 900})
    page.get_by_text("Open synthetic demo").click()
    page.locator("#rows tr").first.wait_for()
    assert "Synthetic" in page.locator(".mode").inner_text()
    assert page.evaluate("candles.length") == 120
    assert page.evaluate("trades.length") == 96
    assert page.evaluate("pools.size") == 7
    page.click("#monitor")
    assert page.locator(".signalRow").count() > 0
    page.click("#marketTabs button:nth-child(2)")
    page.locator("#inlinePools button").first.wait_for()
    page.click("#marketTabs button:nth-child(3)")
    page.locator("#inlineLaunches button").first.wait_for()
    page.click("#launchpad")
    page.locator("#launchRows button").first.wait_for()
    page.click("#hideStream")
    page.click("#identity button")
    page.click("#favorites")
    page.locator("#results button").first.wait_for()
    page.click("#close")
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert not blocked, blocked
    assert not errors, errors
    browser.close()
print("Public synthetic demo: offline, charts, signals, pools, launches, watchlist, mobile passed")
