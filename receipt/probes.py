"""What each computer-use agent captures, and the typed shape it must answer in.

Three H Agents API sessions run in parallel against the page a customer is about to buy from:
  product - what the product page promises (price, delivery, stock, claims)
  returns - what the returns policy promises
  terms   - what the guarantee / price promise / terms of sale promise
Every claim carries a verbatim quote and the page it came from. core.py hashes and diffs them.
"""
from __future__ import annotations

import re
from typing import List, Optional

from pydantic import BaseModel, Field, field_validator


def _none_to_list(v):
    if v is None:
        return []
    if isinstance(v, str):
        return [v] if v.strip() else []
    return v


def _safe_url(v):
    """Agents read untrusted pages: only keep plain http(s) links."""
    if not isinstance(v, str):
        return ""
    v = v.strip()
    return v if re.match(r"^https?://[^\s\"'<>]+$", v, re.I) else ""


_ABSENT = re.compile(r"^\s*(n/?a|none|unknown|not (explicitly )?(stated|shown|found|available|specified)\b.*)$", re.I)


def _none_to_str(v):
    """Absent is empty: 'Not explicitly stated on the page' must not become a value we then diff."""
    if v is None:
        return ""
    s = str(v).strip()
    return "" if _ABSENT.match(s) else s


class ProductPromise(BaseModel):
    product_name: str = Field(description="Exact product name as shown on the page.")
    seller: str = Field(default="", description="Who sells it (retailer or marketplace seller name).")
    price_gbp: Optional[float] = Field(default=None, description="Current selling price in GBP as a number, e.g. 249.99. null if not shown.")
    was_price_gbp: Optional[float] = Field(default=None, description="Crossed-out 'was' price in GBP if shown, else null.")
    in_stock: Optional[bool] = Field(default=None, description="True if the page says it is in stock / available to buy.")
    delivery_promise: str = Field(default="", description="Verbatim delivery promise text, e.g. 'Free delivery by Tuesday 2 December'.")
    delivery_cost_gbp: Optional[float] = Field(default=None, description="Standard delivery cost in GBP; 0 if free; null if not shown.")
    other_claims: List[str] = Field(default_factory=list, description="Other verbatim promises on the product page: guarantees, 'free returns', 'price match', bundled extras.")
    key_quote: str = Field(default="", description="Verbatim sentence showing the price and/or delivery promise.")
    evidence_url: str = Field(default="", description="URL of the product page.")
    summary: str = Field(description="One sentence: what this page promises the buyer.")

    _lists = field_validator("other_claims", mode="before")(_none_to_list)
    _strs = field_validator("seller", "delivery_promise", "key_quote", mode="before")(_none_to_str)
    _url = field_validator("evidence_url", mode="before")(lambda v: _safe_url(v))


class ReturnsPromise(BaseModel):
    returns_days: Optional[int] = Field(default=None, description="How many days the customer has to return it, as a number. null if not found.")
    free_returns: Optional[bool] = Field(default=None, description="True if returns are free for the customer, false if the customer pays, null if unclear.")
    return_cost_gbp: Optional[float] = Field(default=None, description="Cost to the customer of a return in GBP, 0 if free, null if not stated.")
    refund_method: str = Field(default="", description="How the refund is paid (original payment method, store credit, ...).")
    exclusions: List[str] = Field(default_factory=list, description="Items or conditions excluded from returns, verbatim where possible.")
    policy_last_updated: str = Field(default="", description="The 'last updated' date printed on the policy page, verbatim, or empty.")
    key_quote: str = Field(default="", description="Verbatim sentence stating the returns window.")
    evidence_url: str = Field(default="", description="URL of the returns policy page.")
    summary: str = Field(description="One sentence: what the returns policy promises.")

    _lists = field_validator("exclusions", mode="before")(_none_to_list)
    _strs = field_validator("refund_method", "policy_last_updated", "key_quote", mode="before")(_none_to_str)
    _url = field_validator("evidence_url", mode="before")(lambda v: _safe_url(v))


class TermsPromise(BaseModel):
    guarantee_years: Optional[float] = Field(default=None, description="Length of the manufacturer or retailer guarantee/warranty in years, as stated for this product or in general terms. null if not found.")
    price_promise: str = Field(default="", description="Verbatim price-match or price-promise wording, or empty if none.")
    cancellation_days: Optional[int] = Field(default=None, description="Days the customer has to cancel an online order under the terms (often 14). null if not found.")
    terms_last_updated: str = Field(default="", description="The 'last updated' or version date printed on the terms of sale, verbatim, or empty.")
    key_quotes: List[str] = Field(default_factory=list, description="Up to 3 verbatim sentences stating the guarantee, price promise or cancellation right.")
    evidence_url: str = Field(default="", description="URL of the terms / guarantee page.")
    summary: str = Field(description="One sentence: what the terms promise the buyer.")

    _lists = field_validator("key_quotes", mode="before")(_none_to_list)
    _strs = field_validator("price_promise", "terms_last_updated", mode="before")(_none_to_str)
    _url = field_validator("evidence_url", mode="before")(lambda v: _safe_url(v))


GUARDRAILS = (
    "Rules: Read-only. Do NOT log in, create an account, add to basket, start checkout, or submit any form. "
    "Do not enter personal data; if a delivery estimate needs a postcode you may type SW1A 1AA into the "
    "delivery checker only. Accept or close cookie banners. Copy quotes EXACTLY as written on the page. "
    "If the site blocks you, say so in the summary and answer with what you could see."
)

PROBES = {
    "product": {
        "title": "What the page promises",
        "schema": ProductPromise,
        "task": (
            "Open {url}. This is the product page a customer is about to buy from. Record exactly what it "
            "promises: product name, seller, current price, any 'was' price, stock status, the delivery promise "
            "and delivery cost, and any other promises on the page (guarantees, free returns, price match). "
            "Copy the wording verbatim."
        ),
    },
    "returns": {
        "title": "What returns promise",
        "schema": ReturnsPromise,
        "task": (
            "Open {url}, then find {name}'s returns and refunds policy (footer, help centre or the product page). "
            "Record the returns window in days, whether returns are free, the cost if not, how refunds are paid, "
            "exclusions, and any 'last updated' date on the policy. Copy the key sentence verbatim."
        ),
    },
    "terms": {
        "title": "What the terms promise",
        "schema": TermsPromise,
        "task": (
            "Open {url}, then find {name}'s terms and conditions of sale and any guarantee or price-promise page. "
            "Record the guarantee length for this kind of product, any price-match promise, the number of days "
            "to cancel an online order, and the 'last updated' date of the terms. Copy up to 3 key sentences verbatim."
        ),
    },
}


def build_task(key: str, url: str, name: str) -> str:
    return PROBES[key]["task"].format(url=url, name=name) + "\n\n" + GUARDRAILS
