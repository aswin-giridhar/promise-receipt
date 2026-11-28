"""A small fictional shop we control, so the demo can show a promise actually changing.

Served on its own port and exposed with a tunnel, so the H cloud browser can reach it. Only the shop
is exposed; the switch that changes it lives in the main app (not tunnelled).

Run:  ..\\.venv\\Scripts\\python -m uvicorn demo_shop:app --port 8002
      cloudflared tunnel --url http://127.0.0.1:8002
"""
from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse

STATE = Path(__file__).parent / "demo_shop_state.json"

VERSIONS = {
    "before": {"price": "89.00", "was": "119.00", "delivery": "Free next-day delivery if you order by 8pm",
               "returns_days": 60, "free_returns": True, "guarantee": 3, "updated": "1 September 2026"},
    "after": {"price": "109.00", "was": "119.00", "delivery": "Delivery £4.95, arrives in 3-5 working days",
              "returns_days": 14, "free_returns": False, "guarantee": 1, "updated": "28 November 2026"},
}


def state() -> dict:
    try:
        v = json.loads(STATE.read_text(encoding="utf-8")).get("version", "before")
    except Exception:
        v = "before"
    return VERSIONS.get(v, VERSIONS["before"])


app = FastAPI(title="Hearth & Kettle (demo shop)")

CSS = """<style>body{font:16px/1.5 Georgia,serif;max-width:860px;margin:0 auto;padding:20px;color:#222}
nav a{margin-right:16px;color:#7a3e1d}.banner{background:#fff4d6;border:1px solid #e0c27a;padding:8px 12px;font:13px sans-serif}
.price{font-size:34px;font-weight:bold}.was{text-decoration:line-through;color:#888;margin-left:10px}
.box{border:1px solid #ddd;padding:14px;margin:14px 0}footer{margin-top:40px;border-top:1px solid #ddd;padding-top:10px;font-size:14px}</style>"""


def page(title: str, body: str) -> HTMLResponse:
    return HTMLResponse(f"""<!doctype html><html lang=en><head><meta charset=utf-8><title>{title} | Hearth &amp; Kettle</title>{CSS}</head>
<body><div class=banner>Demo shop for the Promise Receipt hackathon project. Not a real retailer.</div>
<h2>Hearth &amp; Kettle</h2><nav><a href="/">Shop</a><a href="/returns">Returns</a><a href="/terms">Terms of sale</a></nav>
{body}<footer><a href="/returns">Returns &amp; refunds</a> · <a href="/terms">Terms &amp; conditions</a> · Hearth &amp; Kettle Ltd (fictional)</footer></body></html>""")


@app.get("/")
def product():
    s = state()
    return page("Copper Whistling Kettle 1.8L", f"""
<h1>Copper Whistling Kettle 1.8L</h1>
<p>Sold by Hearth &amp; Kettle.</p>
<div class=price>£{s['price']}<span class=was>£{s['was']}</span></div>
<p><b>In stock.</b></p>
<div class=box><b>Delivery:</b> {s['delivery']}.</div>
<div class=box>{s['guarantee']}-year Hearth &amp; Kettle guarantee. {'Free returns within ' + str(s['returns_days']) + ' days.' if s['free_returns'] else 'Returns accepted within ' + str(s['returns_days']) + ' days.'}</div>
<button disabled>Add to basket</button>""")


@app.get("/returns")
def returns():
    s = state()
    cost = "Returns are free: use the prepaid label in your parcel." if s["free_returns"] else "Return postage of £6.50 is deducted from your refund."
    return page("Returns and refunds", f"""
<h1>Returns and refunds</h1><p><i>Last updated: {s['updated']}</i></p>
<p>You can return any item within {s['returns_days']} days of delivery for a full refund to your original payment method.</p>
<p>{cost}</p><p>Personalised items and opened descaler sachets cannot be returned.</p>""")


@app.get("/terms")
def terms():
    s = state()
    return page("Terms and conditions of sale", f"""
<h1>Terms and conditions of sale</h1><p><i>Last updated: {s['updated']}</i></p>
<p>1. All kettles carry a {s['guarantee']}-year Hearth &amp; Kettle guarantee against manufacturing defects.</p>
<p>2. You may cancel an online order within 14 days of delivery under the Consumer Contracts Regulations.</p>
<p>3. Price promise: if you find the same kettle cheaper at a UK retailer within 7 days, we will refund the difference.</p>""")
