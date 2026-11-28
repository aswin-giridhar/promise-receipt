"""Record the real app while three H agents run a live check of the IKEA receipt."""
import sys, time
from playwright.sync_api import sync_playwright
out = sys.argv[1]
with sync_playwright() as p:
    b = p.chromium.launch(executable_path=r"C:\Program Files\Google\Chrome\Application\chrome.exe")
    ctx = b.new_context(viewport={"width": 1400, "height": 900}, record_video_dir=out, record_video_size={"width": 1400, "height": 900})
    pg = ctx.new_page()
    pg.goto("http://127.0.0.1:8001/"); pg.wait_for_timeout(2500)
    # IKEA card is the second stub; press its Check now
    pg.locator(".stub").filter(has_text="BILLY").locator("text=Check now").click()
    t0 = time.time()
    while time.time() - t0 < 330:
        pg.wait_for_timeout(5000)
        if pg.locator("#result:not(.hidden) .verdict").count():
            pg.wait_for_timeout(1500); pg.locator(".out").scroll_into_view_if_needed(); pg.wait_for_timeout(6000); break
    print("elapsed", round(time.time() - t0))
    ctx.close(); b.close()
