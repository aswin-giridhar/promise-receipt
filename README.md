# Promise Receipt

**You get a receipt for what you paid. Get one for what they promised.**

Customers lose disputes because they cannot prove what the website said when they bought: the price,
the delivery date, the 60-day free returns, the 3-year guarantee. Pages change, and the old version is gone.

Promise Receipt sends three H computer-use agents (H Agents API) to the real product page before you buy:

| Agent | Captures |
|---|---|
| What the page promises | price, was-price, stock, delivery promise and cost, other claims |
| What returns promise | returns window, free or paid returns, refund method, exclusions, policy date |
| What the terms promise | guarantee length, price promise, cancellation right, terms date |

Every promise is a typed field with a **verbatim quote** and the **page it came from**. The final screenshot of
each agent is stored under its own SHA-256, and everything is **sealed** into a receipt hash. Edit the
receipt afterwards and the seal breaks.

**Check now** sends the agents back to the exact pages the receipt quoted. Code (never the AI) diffs then
vs now, marks each change *worse* or *better* for you, and drafts a complaint letter from the sealed facts.
Wording differences between two agent runs are shown as *reworded* and never count as a broken promise.

**Watch this receipt** hands the re-check to **H Schedules**: one schedule per agent re-reads the exact page the
receipt quoted, on H's own timer (every 15 minutes, 6 times by default), whether or not this app is open. Each
scheduled session returns the same typed answer (the schema is passed as `agent.answer_format`), is validated with
the same pydantic model, and is diffed against the sealed promises. Answered sessions are cancelled to free the slot.
Stop watching deletes the schedules.

Agents are read-only: no basket, no login, no forms. You can watch, steer or stop each one.

## Run

```powershell
uv pip install --python ..\.venv\Scripts\python.exe -r requirements.txt
copy ..\exit-score\.env.example .env   # add HAI_API_KEY and ELEVENLABS_API_KEY
..\.venv\Scripts\python -m uvicorn app:app --port 8001
```

Open http://127.0.0.1:8001 and paste a product page URL.

### Demo shop (to show a promise changing)

A real retailer will not change its returns policy on cue, so the repo includes **Hearth & Kettle**, a
fictional shop we control, clearly labelled as a demo on every page:

```powershell
..\.venv\Scripts\python -m uvicorn demo_shop:app --port 8002
cloudflared tunnel --url http://127.0.0.1:8002     # gives a public https URL the cloud browser can open
```

Open http://127.0.0.1:8001/?demo, capture the tunnel URL, press **move the goalposts**, then **Check now**.

## Layout

- `receipt/probes.py`: agent tasks, guardrails, typed answer schemas
- `receipt/core.py`: seal, seal check, then-vs-now diff with direction of harm, dispute letter
- `app.py`: FastAPI server: parallel agents, live events (SSE), steering, screenshot proxy, evidence store, voice
- `demo_shop.py`: the fictional shop
- `static/index.html`: the UI
