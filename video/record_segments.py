"""Record each narrated segment of the real app as browser video, scrolled to fit its voiceover length."""
import json, sys, shutil, pathlib
from playwright.sync_api import sync_playwright
D = json.load(open("video/durations.json"))
OUT = pathlib.Path("video/seg_raw"); OUT.mkdir(exist_ok=True)
APP = "http://127.0.0.1:8001/"
SHOP = sys.argv[1]
LEAD = 1500

def glide(pg, to_y, ms):
    """Scroll smoothly from the current position to to_y over ms milliseconds."""
    pg.evaluate("""([y,ms])=>new Promise(r=>{const s=scrollY,t0=performance.now();function f(t){const k=Math.min(1,(t-t0)/ms);scrollTo(0,s+(y-s)*(k<.5?2*k*k:1-Math.pow(-2*k+2,2)/2));k<1?requestAnimationFrame(f):r()}requestAnimationFrame(f)})""", [to_y, ms])

def y_of(pg, sel):
    return pg.evaluate(f"(()=>{{const e=document.querySelector('{sel}');return e?e.getBoundingClientRect().top+scrollY-30:0}})()")

def record(b, name, fn):
    ctx = b.new_context(viewport={"width": 1400, "height": 900}, record_video_dir=str(OUT / name), record_video_size={"width": 1400, "height": 900})
    pg = ctx.new_page()
    ms = int(D[name] * 1000) + 400
    fn(pg, ms)
    ctx.close()
    vid = next((OUT / name).glob("*.webm"))
    shutil.move(str(vid), str(OUT / f"{name}.webm")); shutil.rmtree(OUT / name)
    print(name, "recorded")

def open_receipt(pg, text):
    pg.goto(APP); pg.wait_for_timeout(1200)
    pg.locator(".stub").filter(has_text=text).locator("text=View").click(); pg.wait_for_timeout(2500)
    pg.evaluate("scrollTo(0,0)"); pg.wait_for_timeout(100)

def hook(pg, ms):
    pg.goto(APP); pg.wait_for_timeout(LEAD)
    pg.wait_for_timeout(ms * 0.6); glide(pg, 560, int(ms * 0.35)); pg.wait_for_timeout(ms * 0.05)

def receipt(pg, ms):
    open_receipt(pg, "BILLY")
    y = y_of(pg, ".paper"); pg.evaluate(f"scrollTo(0,{y})"); pg.wait_for_timeout(LEAD)
    glide(pg, y + 1150, int(ms * 0.85)); pg.wait_for_timeout(ms * 0.15)

def diff(pg, ms):
    pg.goto(SHOP + "returns"); pg.wait_for_timeout(LEAD)
    pg.wait_for_timeout(ms * 0.22)
    open_receipt(pg, "Kettle")
    y = y_of(pg, ".side .panel"); pg.evaluate(f"scrollTo(0,{y})")
    pg.wait_for_timeout(ms * 0.35); glide(pg, y + 300, int(ms * 0.25)); pg.wait_for_timeout(ms * 0.1)

def letter(pg, ms):
    open_receipt(pg, "Kettle")
    y = y_of(pg, "#letter"); pg.evaluate(f"scrollTo(0,{y-120})"); pg.wait_for_timeout(LEAD + ms)

def watch(pg, ms):
    open_receipt(pg, "Kettle"); pg.wait_for_timeout(3000)
    y = y_of(pg, "#watch"); pg.evaluate(f"scrollTo(0,{y})"); pg.wait_for_timeout(LEAD)
    pg.wait_for_timeout(ms * 0.55); glide(pg, y + 350, int(ms * 0.35)); pg.wait_for_timeout(ms * 0.1)

def close(pg, ms):
    pg.goto(APP); pg.wait_for_timeout(LEAD + ms)

with sync_playwright() as p:
    b = p.chromium.launch(executable_path=r"C:\Program Files\Google\Chrome\Application\chrome.exe")
    for n, f in [("hook", hook), ("receipt", receipt), ("diff", diff), ("letter", letter), ("watch", watch), ("close", close)]:
        record(b, n, f)
    b.close()
