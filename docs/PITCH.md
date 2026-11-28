# Promise Receipt: pitch kit

## One-liner

**You get a receipt for what you paid. Promise Receipt gives you one for what they promised.**

## The 2-minute pitch (about 280 words)

> Think of the last time a shop let you down. The delivery date slipped. The "free returns" turned out to cost
> six pounds fifty. The guarantee was shorter than you remembered. You complained, and lost, because you couldn't
> prove what the website said on the day you bought. That page has changed since. Your bank statement proves what
> you paid; nothing proves what you were promised.
>
> Promise Receipt does. Paste a product page before you buy. Three H computer-use agents open the real site in
> parallel: one reads the product page, one finds the returns policy, one finds the terms of sale. You watch them
> live, and you can steer or stop them. Each promise comes back as a typed field, with the exact sentence and the
> page it came from. The screenshots are hashed and the receipt is sealed with SHA-256, alongside the IDs of the H
> agent sessions that read the pages: an independent record of the runs held by a third party.
>
> *(demo: capture)*
>
> Later, press Check now. The same agents go back to the exact pages the receipt quoted. Code, not the AI, compares
> then and now, and marks each change as worse or better for you. If a promise was broken, your complaint letter is
> already drafted from the sealed facts.
>
> *(demo: move the goalposts, check)*
>
> And you don't have to remember to check. Press Watch, and H's own scheduler sends the agents back every fifteen
> minutes until your order arrives, even with this app closed. The receipt watches itself.
>
> Why computer use? Because promises are scattered: the price is on the product page, the returns window is three
> clicks into a help centre, the guarantee is in clause 7 of the terms. No API gives you all three; a careful
> customer would have to click through each and screenshot them. Nobody does. The agents do it in five minutes.
>
> Promise Receipt: keep the receipt for the promise.

## Live demo script (about 2 minutes)

**Before going on stage**
- Servers: `..\.venv\Scripts\python -m uvicorn app:app --port 8001` and `... demo_shop:app --port 8002`,
  plus `cloudflared tunnel --url http://127.0.0.1:8002`. Note the tunnel URL; it changes on every restart.
- Open http://127.0.0.1:8001/?demo. Shop switch on **honest**.
- No other agent runs in the 5 minutes before (the account has 3 parallel slots).

**On stage**
1. Paste the IKEA BILLY URL and press **Capture**. Three cards boot (~60s). Talk over it.
2. Open the recorded **IKEA** receipt: £55, 365-day free returns, 14-day cancellation, terms dated 01/06/2025,
   three hashed screenshots, "seal intact".
3. Switch to the demo shop. Open the recorded **Hearth & Kettle** receipt (captured when the shop was honest).
   Press **move the goalposts** (price £89→£109, free 60-day returns→14 days paid, 3-year→1-year guarantee).
4. Open the recorded check (a real run against the shop after the switch, 14:31): **Promise broken**, 6 promises
   worse (price, delivery, returns window, free returns, return cost, guarantee), 0 false alarms. Show the letter.
5. Show the **Watch** panel on the Hearth & Kettle receipt: three H schedules, their runs, next fire time, and the
   verdict computed from the scheduled sessions' answers. Press nothing else: it updates itself every 20s.
6. If the live IKEA capture finished, show it sealed. If not: "it takes as long as a careful customer would."

## Likely Q&A

- **"Isn't this just a screenshot?"** A screenshot is one page and proves nothing about when it was taken or
  whether it was edited. The receipt is three pages found by navigating, typed, quoted, hashed and sealed, and it
  can be re-checked automatically.
- **"Your hash is self-made. Why would a retailer believe it?"** Alone, it only shows the receipt is internally
  consistent: whoever holds it could recompute it. The independent part is the H session record of each run, held by H.
  Anchoring the hash with a trusted timestamp (RFC 3161 or OpenTimestamps) is the next step; we haven't built it.
- **"The agent could misread the page."** Every field carries the verbatim quote and the page URL, and unverified
  agents are shown as not checked, never as changes. Wording differences between runs are "reworded" and never
  count as a broken promise; only numbers and yes/no facts do.
- **"Why a demo shop?"** Real retailers don't change their returns policy on cue. The shop is fictional, labelled
  on every page, and the IKEA receipt shows the same pipeline on a real site.
- **"Isn't this ProofSnap / the Wayback Machine?"** Those capture a page you point them at. Promise Receipt finds the
  returns and terms pages itself, turns every promise into a typed, quoted field, re-checks them, and says which changes
  are worse for you. Wayback gives an independent timestamp, which is why anchoring is our next step.
- **"Who pays?"** Shoppers free, as a button at checkout. Claims and chargeback firms are a hypothesis we haven't tested.
- **"What if the agent can't re-read a page?"** That row shows as not found now and the verdict becomes "Partly checked".
  A blank re-read never counts as a broken promise, and a letter is only drafted when something got worse.
