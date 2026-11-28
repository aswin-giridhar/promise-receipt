"""Promise Receipt: get a receipt for what the website promised, not just for what you paid.

Capture: three H computer-use agents read the real product page, the returns policy and the terms of
sale in parallel, and report every promise as typed fields with a verbatim quote and its page. The
promises and the SHA-256 of each evidence screenshot are sealed into a receipt.

Check: later, the same agents revisit the same pages. Code diffs the sealed promises against what the
site says now, marks each change better/worse for the customer, and drafts a dispute letter.

Run:  ..\\.venv\\Scripts\\python -m uvicorn app:app --port 8001
"""
from __future__ import annotations

import base64
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel

from receipt.core import check_seal, compare, dispute_letter, seal, sha256
from receipt.probes import PROBES, build_task

ROOT = Path(__file__).parent
load_dotenv(ROOT / ".env", override=True)

RECEIPTS = ROOT / "receipts"
EVIDENCE = RECEIPTS / "evidence"
LOGS = ROOT / "logs"
for d in (RECEIPTS, EVIDENCE, LOGS):
    d.mkdir(exist_ok=True)

AGENT = os.getenv("RECEIPT_AGENT", os.getenv("EXITSCORE_AGENT", "h/web-surfer-flash"))
MAX_TIME_S = float(os.getenv("RECEIPT_MAX_TIME_S", "300"))
QUEUE_ALLOWANCE_S = float(os.getenv("RECEIPT_QUEUE_ALLOWANCE_S", "1200"))
MAX_STEPS = int(os.getenv("RECEIPT_MAX_STEPS", "40"))
ELEVEN_VOICE = os.getenv("ELEVENLABS_VOICE_ID", "JBFqnCBsd6RMkjVDRZzb")
SHOT_HOSTS = ("https://agp.eu.hcompany.ai/", "https://agp.hcompany.ai/")

_client = None


def client():
    global _client
    if _client is None:
        key = os.getenv("HAI_API_KEY", "").strip()
        if not key:
            raise HTTPException(400, "HAI_API_KEY is empty: add it to .env and restart.")
        from hai_agents import Client

        kwargs: Dict[str, Any] = {"api_key": key}
        if os.getenv("HAI_REGION", "eu").lower() == "us":
            from hai_agents import HaiAgentsEnvironment

            kwargs["environment"] = HaiAgentsEnvironment.US
        _client = Client(**kwargs)
    return _client


def now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S %Z")


HOST_RE = re.compile(r"^[a-z0-9-]+(\.[a-z0-9-]+)+$")
RID_RE = re.compile(r"^[0-9a-f]{12}$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")


def normalise(target: str) -> tuple[str, str, str]:
    target = target.strip()
    if not re.match(r"^https?://", target, re.I):
        target = "https://" + target
    if not re.match(r"^https?://[^\s\"'<>]+$", target, re.I):
        raise HTTPException(400, "Paste a product page URL")
    host = (urlparse(target).hostname or "").rstrip(".").lower()
    domain = host[4:] if host.startswith("www.") else host
    if not HOST_RE.match(domain):
        raise HTTPException(400, "Paste a product page URL, e.g. https://www.argos.co.uk/product/...")
    labels = domain.split(".")
    core = labels[-3] if len(labels) >= 3 and labels[-2] in ("co", "com", "org") else labels[-2] if len(labels) >= 2 else labels[0]
    return target, core.replace("-", " ").title(), domain


# ----------------------------------------------------------------------------- jobs


class Job:
    def __init__(self, kind: str, url: str, name: str, domain: str, receipt: Optional[Dict[str, Any]] = None):
        self.id = uuid.uuid4().hex[:10]
        self.kind, self.url, self.name, self.domain, self.receipt = kind, url, name, domain, receipt
        self.events: List[Dict[str, Any]] = []
        self.results: Dict[str, Dict[str, Any]] = {}
        self.handles: Dict[str, Any] = {}
        self.last_shot: Dict[str, str] = {}
        self.lock = threading.Lock()
        self.started = time.time()
        self.done = False
        self.log = (LOGS / f"{domain}-{kind}-{self.id}.jsonl").open("a", encoding="utf-8")

    def emit(self, ev: Dict[str, Any]) -> None:
        ev = {"t": round(time.time() - self.started, 1), **ev}
        with self.lock:
            self.events.append(ev)

    def raw(self, probe: str, data: Any) -> None:
        try:
            self.log.write(json.dumps({"probe": probe, "event": data}, default=str)[:20000] + "\n")
            self.log.flush()
        except Exception:
            pass


JOBS: Dict[str, Job] = {}


def _walk(obj: Any):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k, v
            yield from _walk(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk(v)


TEXT_KEYS = {"text", "message", "content", "thought", "reasoning", "description", "summary", "note", "action"}


def parse_event(d: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for k, v in _walk(d):
        if k == "live_view_url" and isinstance(v, str):
            out["live"] = v
        elif k == "image" and isinstance(v, dict) and isinstance(v.get("source"), str):
            src, typ = v["source"], str(v.get("type", ""))
            if "url" in typ or src.startswith("http"):
                out["shot"] = src
            elif src:
                out["shot"] = f"data:{v.get('media_type') or 'image/png'};base64,{src}"
        elif k in TEXT_KEYS and isinstance(v, str) and "line" not in out:
            s = v.strip()
            if 3 < len(s) < 2000 and not s.startswith(("data:", "http")) and "base64" not in s[:40]:
                out["line"] = s[:220]
    return out


def fetch_image(src: str) -> bytes:
    """Bytes of an agent screenshot (H-hosted URL behind auth, or an inline data URI)."""
    if src.startswith("data:"):
        return base64.b64decode(src.split(",", 1)[1])
    if not src.startswith(SHOT_HOSTS):
        raise ValueError("not an H screenshot URL")
    key = os.getenv("HAI_API_KEY", "").strip()
    r = httpx.get(src, headers={"Authorization": f"Bearer {key}"}, follow_redirects=True, timeout=30)
    if r.status_code != 200 or not r.headers.get("content-type", "").startswith("image"):
        raise ValueError(f"screenshot fetch failed: {r.status_code}")
    return r.content


def run_probe(job: Job, key: str) -> None:
    spec = PROBES[key]
    schema = spec["schema"]
    result: Dict[str, Any] = {"status": "running"}
    job.results[key] = result
    job.emit({"type": "status", "probe": key, "status": "starting"})
    url = job.url
    if job.receipt:
        # A check revisits the very pages the receipt quoted, not just the homepage.
        ev = (job.receipt.get("promises", {}).get(key) or {}).get("evidence_url")
        url = ev or job.url
    handle = None
    try:
        from hai_agents.polling import AnswerValidationError

        task = build_task(key, url, job.name)
        if job.receipt and url != job.url:
            task += f"\n\nThe product being bought is at {job.url}."
        handle = client().start_session(
            agent=AGENT, messages=task, answer_schema=schema,
            max_time_s=MAX_TIME_S, max_steps=MAX_STEPS, queue=True,
        )
        job.handles[key] = handle
        result["session_id"] = handle.id
        job.emit({"type": "status", "probe": key, "status": "running", "session_id": handle.id})
        try:
            s = handle.get()
            if getattr(s, "agent_view_url", None):
                result["agent_view_url"] = s.agent_view_url
                job.emit({"type": "agent_view", "probe": key, "url": s.agent_view_url})
        except Exception as exc:
            job.raw(key, {"agent_view_error": str(exc)})

        steps = 0
        for ev in handle.stream(timeout_seconds=MAX_TIME_S + QUEUE_ALLOWANCE_S):
            d = ev.model_dump(mode="json") if hasattr(ev, "model_dump") else ev
            job.raw(key, d)
            info = parse_event(d if isinstance(d, dict) else {"v": d})
            if "live" in info:
                job.emit({"type": "live", "probe": key, "url": info["live"]})
            if "shot" in info:
                steps += 1
                job.last_shot[key] = info["shot"]
                job.emit({"type": "shot", "probe": key, "src": info["shot"], "step": steps})
            if "line" in info:
                job.emit({"type": "log", "probe": key, "line": info["line"]})

        try:
            res = handle.wait_for_completion(timeout_seconds=60)
        except AnswerValidationError as exc:
            result.update(status="unverified", raw=str(exc.raw)[:2000], error="Agent answer did not match the schema")
            return
        result["agent_status"] = str(res.status)
        if isinstance(res.answer, schema):
            result["finding"] = res.answer.model_dump()
            result["status"] = "done"
        else:
            result.update(status="unverified", raw=str(res.answer)[:2000], error=res.error or "No structured answer")
    except HTTPException as exc:
        result.update(status="error", error=exc.detail)
    except Exception as exc:
        result.update(status="error", error=f"{type(exc).__name__}: {exc}"[:500])
    finally:
        if handle is not None:
            try:
                handle.cancel()  # release the parallel slot whatever happened
            except Exception:
                pass
        job.emit({"type": "result", "probe": key, "result": result})


def save_evidence(job: Job) -> Dict[str, Any]:
    """Store each probe's last screenshot content-addressed by its SHA-256 (the hash is the filename)."""
    out: Dict[str, Any] = {}
    for key, src in job.last_shot.items():  # missing ones are recorded by the caller, not dropped silently
        try:
            b = fetch_image(src)
        except Exception as exc:
            job.raw(key, {"evidence_error": str(exc)})
            continue
        h = sha256(b)
        (EVIDENCE / f"{h}.png").write_bytes(b)
        out[key] = {"sha256": h, "bytes": len(b)}
    return out


def run_job(job: Job) -> None:
    threads = [threading.Thread(target=run_probe, args=(job, k), daemon=True) for k in PROBES]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    try:
        evidence = save_evidence(job)
        if job.kind == "capture":
            promises = {k: r["finding"] for k, r in job.results.items() if r.get("status") == "done"}
            if not promises:
                job.emit({"type": "failed", "error": "No agent returned a verified answer, so there is nothing to seal."})
            else:
                rec = {
                    "seal_v": 2,
                    "url": job.url, "domain": job.domain, "name": job.name,
                    "captured_at": now(), "agent": AGENT,
                    "captured_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "evidence_missing": sorted(k for k in promises if k not in evidence),
                    "promises": promises,
                    "evidence": evidence,
                    "unverified": sorted(k for k in PROBES if k not in promises),
                    "sessions": {k: r.get("session_id") for k, r in job.results.items()},
                }
                rec["hash"] = seal(rec)
                rec["id"] = rec["hash"][:12]
                (RECEIPTS / f"{rec['id']}.json").write_text(json.dumps(rec, indent=2, default=str), encoding="utf-8")
                job.emit({"type": "receipt", "receipt": rec, "sealed": check_seal(rec)})
        else:
            rec = job.receipt
            checked_at = now()
            diff = compare(rec.get("promises", {}), job.results)
            diff["checked_at"] = checked_at
            diff["evidence_now"] = evidence
            diff["now"] = {k: r.get("finding") for k, r in job.results.items() if r.get("status") == "done"}
            if diff["worse"] > 0:  # a letter only when something got worse for the customer
                diff["letter"] = dispute_letter(rec, diff, checked_at)
            record = {"receipt_id": rec["id"], **diff}
            (RECEIPTS / f"{rec['id']}.check-{int(time.time())}.json").write_text(json.dumps(record, indent=2, default=str), encoding="utf-8")
            job.emit({"type": "diff", "diff": diff, "receipt": rec, "sealed": check_seal(rec)})
    except Exception as exc:
        job.emit({"type": "failed", "error": f"{type(exc).__name__}: {exc}"[:400]})
    finally:
        job.done = True
        job.log.close()


# ----------------------------------------------------------------------------- HTTP API

app = FastAPI(title="Promise Receipt")


class CaptureIn(BaseModel):
    target: str
    name: Optional[str] = None


@app.get("/")
def index():
    return FileResponse(ROOT / "static" / "index.html")


def _start(job: Job) -> Dict[str, Any]:
    JOBS[job.id] = job
    threading.Thread(target=run_job, args=(job,), daemon=True).start()
    return {"id": job.id, "kind": job.kind, "name": job.name, "domain": job.domain,
            "probes": {k: v["title"] for k, v in PROBES.items()}}


@app.post("/api/capture")
def capture(body: CaptureIn):
    url, name, domain = normalise(body.target)
    client()
    display = (body.name or "").strip()[:60] or name
    return _start(Job("capture", url, display, domain))


def load_receipt(rid: str) -> Dict[str, Any]:
    if not RID_RE.match(rid):
        raise HTTPException(400, "Bad receipt id")
    p = RECEIPTS / f"{rid}.json"
    if not p.exists():
        raise HTTPException(404, "No such receipt")
    return json.loads(p.read_text(encoding="utf-8"))


@app.post("/api/check/{rid}")
def check(rid: str):
    rec = load_receipt(rid)
    if not check_seal(rec):
        raise HTTPException(409, "This receipt's seal does not match its contents: it was edited after capture.")
    client()
    return _start(Job("check", rec["url"], rec.get("name") or rec["domain"], rec["domain"], receipt=rec))


@app.get("/api/receipts")
def receipts():
    out = []
    for p in sorted(RECEIPTS.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        if ".check-" in p.name:
            continue
        try:
            r = json.loads(p.read_text(encoding="utf-8"))
            prod = r.get("promises", {}).get("product", {})
            out.append({"id": r["id"], "name": r.get("name"), "product": prod.get("product_name"),
                        "price": prod.get("price_gbp"), "captured_at": r.get("captured_at"), "sealed": check_seal(r)})
        except Exception:
            continue
    return out


@app.get("/api/receipts/{rid}")
def receipt_one(rid: str):
    rec = load_receipt(rid)
    checks = []
    for p in sorted(RECEIPTS.glob(f"{rid}.check-*.json")):
        try:
            checks.append(json.loads(p.read_text(encoding="utf-8")))
        except Exception:
            pass
    return {"receipt": rec, "sealed": check_seal(rec), "checks": checks}


@app.get("/api/evidence/{h}")
def evidence(h: str):
    if not SHA_RE.match(h):
        raise HTTPException(400, "Bad hash")
    p = EVIDENCE / f"{h}.png"
    if not p.exists():
        raise HTTPException(404, "No such evidence")
    return FileResponse(p, media_type="image/png")


@app.get("/api/job/{jid}/events")
def events(jid: str):
    job = JOBS.get(jid)
    if not job:
        raise HTTPException(404, "Unknown job")

    def gen():
        i = 0
        while True:
            with job.lock:
                new = job.events[i:]
                i += len(new)
            for ev in new:
                yield f"data: {json.dumps(ev, default=str)}\n\n"
            if job.done and i >= len(job.events):
                yield "event: end\ndata: {}\n\n"
                return
            time.sleep(0.4)

    return StreamingResponse(gen(), media_type="text/event-stream")


class SteerIn(BaseModel):
    text: str


def _handle(jid: str, key: str):
    job = JOBS.get(jid)
    h = job.handles.get(key) if job else None
    if not h:
        raise HTTPException(404, "That agent is not running")
    return job, h


@app.post("/api/job/{jid}/probe/{key}/message")
def steer(jid: str, key: str, body: SteerIn):
    job, h = _handle(jid, key)
    h.send_message(body.text)
    job.emit({"type": "log", "probe": key, "line": f"You: {body.text}", "user": True})
    return {"ok": True}


@app.post("/api/job/{jid}/probe/{key}/stop")
def stop(jid: str, key: str):
    _, h = _handle(jid, key)
    h.cancel()
    return {"ok": True}


_shot_cache: Dict[str, bytes] = {}


@app.get("/api/shot")
def shot(u: str):
    if not u.startswith(SHOT_HOSTS):
        raise HTTPException(400, "Not an H screenshot URL")
    if u not in _shot_cache:
        try:
            _shot_cache[u] = fetch_image(u)
        except ValueError as exc:
            raise HTTPException(502, str(exc))
        if len(_shot_cache) > 400:
            _shot_cache.clear()
    return Response(_shot_cache[u], media_type="image/png", headers={"Cache-Control": "max-age=3600"})


# ----------------------------------------------------------------------------- watch (H Schedules)
#
# "This receipt watches itself": one H schedule per probe re-reads the exact page the receipt quoted, on
# H's own timer, whether or not this app is open. Reading the watch collects each probe's newest structured
# answer from the scheduled sessions and diffs it against the sealed promises, exactly like a manual check.

WATCH_CRON = os.getenv("RECEIPT_WATCH_CRON", "*/15 * * * *")
WATCH_REPEATS = int(os.getenv("RECEIPT_WATCH_REPEATS", "6"))  # bounded: a watch never runs forever


def watch_path(rid: str) -> Path:
    return RECEIPTS / f"{rid}.watch.json"


def probe_page(rec: Dict[str, Any], key: str) -> str:
    return (rec.get("promises", {}).get(key) or {}).get("evidence_url") or rec["url"]


@app.post("/api/watch/{rid}")
def watch_start(rid: str):
    rec = load_receipt(rid)
    if not check_seal(rec):
        raise HTTPException(409, "This receipt's seal does not match its contents.")
    if watch_path(rid).exists():
        return json.loads(watch_path(rid).read_text(encoding="utf-8"))
    from hai_agents import CronTiming, SessionRequest

    c = client()
    schedules: Dict[str, Any] = {}
    try:
        for key, spec in PROBES.items():
            if key not in rec.get("promises", {}):
                continue
            url = probe_page(rec, key)
            task = build_task(key, url, rec.get("name") or rec["domain"])
            if url != rec["url"]:
                task += f"\n\nThe product being bought is at {rec['url']}."
            sr = SessionRequest(
                agent=AGENT, messages=task,
                overrides={"agent.answer_format": spec["schema"].model_json_schema()},
                max_time_s=MAX_TIME_S, max_steps=MAX_STEPS, queue=True, idle_timeout_s=60,
            )
            s = c.schedules.create_schedule(
                name=f"promise-receipt-{rid}-{key}"[:80], description=f"Re-check {key} promises of receipt {rid}",
                timing=CronTiming(expression=WATCH_CRON, timezone="Europe/London"),
                session_request=sr, repeats=WATCH_REPEATS,
            )
            schedules[key] = s.id
            c.schedules.trigger_schedule(s.id)  # first look now, then on the timer
    except Exception as exc:
        for sid in schedules.values():  # never leave half a watch running
            try:
                c.schedules.delete_schedule(sid)
            except Exception:
                pass
        raise HTTPException(502, f"Could not create the watch: {type(exc).__name__}: {exc}"[:300])
    w = {"receipt_id": rid, "schedules": schedules, "cron": WATCH_CRON, "repeats": WATCH_REPEATS, "created_at": now()}
    watch_path(rid).write_text(json.dumps(w, indent=2), encoding="utf-8")
    return w


def _answer(raw: Any, schema) -> Optional[Dict[str, Any]]:
    """A scheduled session's structured answer, validated with the same schema as a live run; else None."""
    if raw is None:
        return None
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
        return schema.model_validate(data).model_dump()
    except Exception:
        return None


@app.get("/api/watch/{rid}")
def watch_status(rid: str):
    rec = load_receipt(rid)
    if not watch_path(rid).exists():
        return {"watching": False}
    w = json.loads(watch_path(rid).read_text(encoding="utf-8"))
    c = client()
    results: Dict[str, Dict[str, Any]] = {}
    probes_out: Dict[str, Any] = {}
    for key, sid in w["schedules"].items():
        schema = PROBES[key]["schema"]
        info: Dict[str, Any] = {"runs": []}
        try:
            sch = c.schedules.get_schedule(sid)
            info.update(paused=sch.paused, sessions_created=sch.sessions_created,
                        next_run=str(sch.next_run_times[0]) if sch.next_run_times else None)
            runs = c.schedules.list_schedule_runs(sid, size=6).items
        except Exception as exc:
            info["error"] = f"{type(exc).__name__}: {exc}"[:200]
            runs = []
        for run in runs:
            r = {"at": str(run.scheduled_for), "status": str(run.status), "session_id": run.session_id,
                 "manual": run.triggered_manually, "error": run.error}
            if run.session_id and key not in results:
                try:
                    sess = c.sessions.get_session(run.session_id)
                    f = _answer(sess.latest_answer, schema)
                    if f is not None:
                        results[key] = {"status": "done", "finding": f, "session_id": run.session_id, "at": r["at"]}
                        r["answered"] = True
                        try:
                            c.sessions.cancel_session(run.session_id)  # free the parallel slot once answered
                        except Exception:
                            pass
                    else:
                        r["answered"] = False
                except Exception as exc:
                    r["error"] = f"{type(exc).__name__}"[:80]
            info["runs"].append(r)
        probes_out[key] = info
        results.setdefault(key, {"status": "pending"})
    diff = compare(rec.get("promises", {}), results)
    if diff["worse"] > 0:
        diff["letter"] = dispute_letter(rec, diff, now())
    diff["checked_at"] = now()
    return {"watching": True, "watch": w, "probes": probes_out, "diff": diff,
            "answered_at": {k: v.get("at") for k, v in results.items() if v.get("status") == "done"}}


@app.delete("/api/watch/{rid}")
def watch_stop(rid: str):
    if not RID_RE.match(rid):
        raise HTTPException(400, "Bad receipt id")
    if not watch_path(rid).exists():
        return {"watching": False}
    w = json.loads(watch_path(rid).read_text(encoding="utf-8"))
    c = client()
    failed = []
    for sid in w["schedules"].values():
        try:
            c.schedules.delete_schedule(sid)
        except Exception:
            failed.append(sid)
    if failed:
        raise HTTPException(502, f"Could not delete schedules {failed}; try again.")
    watch_path(rid).unlink()
    return {"watching": False}


DEMO_STATE = ROOT / "demo_shop_state.json"


@app.get("/api/demo-shop")
def demo_shop_get():
    try:
        return json.loads(DEMO_STATE.read_text(encoding="utf-8"))
    except Exception:
        return {"version": "before"}


@app.post("/api/demo-shop/{version}")
def demo_shop_set(version: str):
    """Switch the fictional demo shop between its two versions (this app is not tunnelled; the shop is)."""
    if version not in ("before", "after"):
        raise HTTPException(400, "before or after")
    DEMO_STATE.write_text(json.dumps({"version": version}), encoding="utf-8")
    return {"version": version}


class SpeakIn(BaseModel):
    text: str


@app.post("/api/speak")
def speak(body: SpeakIn):
    key = os.getenv("ELEVENLABS_API_KEY", "").strip()
    if not key:
        raise HTTPException(400, "ELEVENLABS_API_KEY is empty in .env")
    r = httpx.post(
        f"https://api.elevenlabs.io/v1/text-to-speech/{ELEVEN_VOICE}",
        headers={"xi-api-key": key, "accept": "audio/mpeg"},
        json={"text": body.text[:600], "model_id": "eleven_multilingual_v2"},
        timeout=60,
    )
    if r.status_code != 200 or not r.headers.get("content-type", "").startswith("audio"):
        raise HTTPException(502, f"ElevenLabs error {r.status_code}: {r.text[:200]}")
    return Response(r.content, media_type="audio/mpeg")
