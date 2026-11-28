"""Receipts and disputes, computed in code (never by the AI).

- seal(): canonical JSON of what was promised + SHA-256 of every evidence screenshot -> receipt hash.
- check_seal(): recompute the hash, so anyone can tell whether a stored receipt was edited.
- compare(): field-by-field diff of a receipt against a fresh capture, with the direction of harm.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Dict, List, Optional, Tuple

SEALED_KEYS = ("url", "domain", "captured_at", "agent", "promises", "evidence")


def canonical(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str).encode("utf-8")


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def seal(receipt: Dict[str, Any]) -> str:
    body = {k: receipt.get(k) for k in SEALED_KEYS}
    return sha256(canonical(body))


def check_seal(receipt: Dict[str, Any]) -> bool:
    return bool(receipt.get("hash")) and seal(receipt) == receipt["hash"]


# ----------------------------------------------------------------------------- comparison

# (probe, field, label, kind, worse_when)
#   kind: money | days | years | bool | text
#   worse_when: "up" (higher is worse for the customer), "down", "false" (True->False is worse), None (neutral)
FIELDS: List[Tuple[str, str, str, str, Optional[str]]] = [
    ("product", "price_gbp", "Price", "money", "up"),
    ("product", "delivery_cost_gbp", "Delivery cost", "money", "up"),
    ("product", "delivery_promise", "Delivery promise", "text", None),
    ("product", "in_stock", "In stock", "bool", "false"),
    ("returns", "returns_days", "Returns window", "days", "down"),
    ("returns", "free_returns", "Free returns", "bool", "false"),
    ("returns", "return_cost_gbp", "Return cost", "money", "up"),
    ("returns", "policy_last_updated", "Returns policy date", "text", None),
    ("terms", "guarantee_years", "Guarantee", "years", "down"),
    ("terms", "cancellation_days", "Cancellation right", "days", "down"),
    ("terms", "price_promise", "Price promise", "text", None),
    ("terms", "terms_last_updated", "Terms date", "text", None),
]


def _norm_text(s: Any) -> str:
    return re.sub(r"[^a-z0-9£.]+", " ", str(s or "").lower()).strip()


def fmt(kind: str, v: Any) -> str:
    if v is None or v == "":
        return "not stated"
    if kind == "money":
        return "free" if float(v) == 0 else f"£{float(v):,.2f}"
    if kind == "days":
        return f"{int(v)} days"
    if kind == "years":
        return f"{v:g} year" + ("" if float(v) == 1 else "s")
    if kind == "bool":
        return "yes" if v else "no"
    return str(v)


def _direction(kind: str, worse_when: Optional[str], old: Any, new: Any) -> str:
    """'worse' | 'better' | 'changed' for a value that differs between capture and now."""
    if worse_when is None or old is None or new is None:
        return "changed"
    if kind == "bool":
        if worse_when == "false":
            return "worse" if (old is True and new is False) else "better"
        return "changed"
    try:
        o, n = float(old), float(new)
    except (TypeError, ValueError):
        return "changed"
    if worse_when == "up":
        return "worse" if n > o else "better"
    if worse_when == "down":
        return "worse" if n < o else "better"
    return "changed"


def compare(old_promises: Dict[str, Any], new_results: Dict[str, Any]) -> Dict[str, Any]:
    """Diff the sealed promises against a fresh capture. Unverified probes never count as 'changed'."""
    rows = []
    for probe, field, label, kind, worse_when in FIELDS:
        o_ok = probe in old_promises
        n_res = new_results.get(probe) or {}
        n_ok = n_res.get("status") == "done"
        old = (old_promises.get(probe) or {}).get(field)
        new = ((n_res.get("finding") or {}).get(field)) if n_ok else None
        if not (o_ok and n_ok):
            status = "unchecked"
        elif (old is None or old == "") and (new is None or new == ""):
            status = "absent"
        elif kind == "text":
            # Two agent runs paraphrase; wording alone never drives the verdict. Shown so a human can read both.
            status = "same" if _norm_text(old) == _norm_text(new) else "reworded"
        elif kind == "money":
            same = old is not None and new is not None and abs(float(old) - float(new)) < 0.005
            status = "same" if same else _direction(kind, worse_when, old, new)
        else:
            status = "same" if old == new else _direction(kind, worse_when, old, new)
        if status == "absent":
            continue
        rows.append({"probe": probe, "field": field, "label": label, "status": status,
                     "then": fmt(kind, old), "now": fmt(kind, new) if n_ok else "not checked"})
    worse = [r for r in rows if r["status"] == "worse"]
    changed = [r for r in rows if r["status"] in ("worse", "better", "changed")]
    unchecked = [r for r in rows if r["status"] == "unchecked"]
    if worse:
        verdict = "broken"
    elif changed:
        verdict = "changed"
    elif unchecked and len(unchecked) == len(rows):
        verdict = "unchecked"
    else:
        verdict = "kept"
    return {"verdict": verdict, "rows": rows, "worse": len(worse), "changed": len(changed), "unchecked": len(unchecked)}


def dispute_letter(receipt: Dict[str, Any], diff: Dict[str, Any], checked_at: str) -> str:
    """Plain-text complaint the customer can send, built only from sealed facts and the fresh check."""
    name = receipt.get("name") or receipt.get("domain")
    p = receipt.get("promises", {}).get("product", {})
    lines = [
        f"To {name} customer services,",
        "",
        f"On {receipt['captured_at']} I viewed {p.get('product_name') or 'a product'} at {receipt['url']}.",
        "At that time your website promised the following. When checked again on "
        f"{checked_at}, it said something different:",
        "",
    ]
    for r in diff["rows"]:
        if r["status"] in ("worse", "changed"):
            lines.append(f"- {r['label']}: then {r['then']}; now {r['now']}.")
    lines += [
        "",
        "I made my decision on the terms shown at the time and ask you to honour them.",
        f"Evidence: receipt {receipt['hash'][:16]} (SHA-256 {receipt['hash']}), with page captures and "
        "verbatim quotes recorded at the time.",
        "",
        "Yours faithfully,",
    ]
    return "\n".join(lines)
