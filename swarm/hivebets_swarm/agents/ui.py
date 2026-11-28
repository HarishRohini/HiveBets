"""Page objects for the HiveBets web app: the ONLY module with selectors, and only data-testid ones.
If the UI changes, fix it here. Every action is recorded as a trajectory step (see trajectory.py).
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any

from playwright.async_api import Page, TimeoutError as PwTimeout

from .trajectory import Recorder

T = lambda tid: f'[data-testid="{tid}"]'  # noqa: E731

SNAPSHOT_JS = """
() => {
  const out = [];
  const els = document.querySelectorAll('[data-testid]');
  for (const el of els) {
    const tid = el.getAttribute('data-testid');
    const r = el.getBoundingClientRect();
    if (r.width === 0 && r.height === 0) continue;
    const tag = el.tagName.toLowerCase();
    const role = el.getAttribute('role') || ({button:'button', a:'link', input:'textbox', select:'combobox', textarea:'textbox'}[tag] || tag);
    let name = (el.getAttribute('aria-label') || el.innerText || el.value || '').replace(/\\s+/g, ' ').trim().slice(0, 50);
    if (el.type === 'password') name = '';
    out.push(`${role} '${name}' [${tid}]`);
    if (out.length > 60) break;
  }
  return out.join(' | ');
}
"""


def cents(text: str | None) -> int | None:
    if not text:
        return None
    m = re.search(r"(\d{1,2})\s*¢", text) or re.fullmatch(r"\s*(\d{1,2})\s*", text)
    return int(m.group(1)) if m else None


def dollars_to_cents(text: str | None) -> int | None:
    if not text:
        return None
    m = re.search(r"(-?)\$?\s*([\d,]+)(?:\.(\d{2}))?", text.replace("+", ""))
    if not m:
        return None
    v = int(m.group(2).replace(",", "")) * 100 + int(m.group(3) or 0)
    return -v if m.group(1) or text.strip().startswith("-") else v


def seconds_left(text: str | None) -> int | None:
    """'04:12' or 'Closes in 04:12' → 252; days/hours → large; closed/resolved → 0."""
    if not text:
        return None
    t = text.lower()
    if "closed" in t or "resolved" in t:
        return 0
    m = re.search(r"(\d+):(\d{2})(?::(\d{2}))?", t)
    if m:
        parts = [int(x) for x in m.groups() if x is not None]
        return parts[0] * 3600 + parts[1] * 60 + parts[2] if len(parts) == 3 else parts[0] * 60 + parts[1]
    m = re.search(r"(\d+)\s*(day|hour|h|min)", t)
    if m:
        n = int(m.group(1))
        return n * {"day": 86400, "hour": 3600, "h": 3600, "min": 60}[m.group(2)]
    return None


@dataclass
class MarketCard:
    id: str
    question: str
    yes_price: int | None
    seconds_left: int | None
    kind: str


@dataclass
class MarketPage:
    id: str
    question: str
    yes_statement: str | None
    no_statement: str | None
    yes_price: int | None
    best_bid: int | None
    best_ask: int | None
    seconds_left: int | None
    resolved: bool
    headlines: list[str] = field(default_factory=list)
    comments: list[tuple[str, str]] = field(default_factory=list)  # (author, text)
    yes_shares: int = 0
    no_shares: int = 0
    available_cents: int | None = None


class UI:
    def __init__(self, page: Page, web_url: str, rec: Recorder):
        self.page = page
        self.web = web_url.rstrip("/")
        self.rec = rec

    # ---------- plumbing ----------
    async def snapshot(self) -> str:
        try:
            return await self.page.evaluate(SNAPSHOT_JS)
        except Exception:
            return ""

    async def _do(self, action: dict[str, Any], fn) -> Any:
        snap = await self.snapshot()
        t0 = time.monotonic()
        try:
            out = await fn()
            self.rec.record(self.page.url, snap, action, True, (time.monotonic() - t0) * 1000)
            return out
        except Exception as e:
            self.rec.record(self.page.url, snap, action, False, (time.monotonic() - t0) * 1000, f"{type(e).__name__}: {e}")
            raise

    async def goto(self, path: str) -> None:
        await self._do({"kind": "goto", "target": path}, lambda: self.page.goto(self.web + path, wait_until="domcontentloaded"))

    async def click(self, tid: str, within=None) -> None:
        loc = (within or self.page).locator(T(tid)).first
        await self._do({"kind": "click", "target": tid}, lambda: loc.click(timeout=8000))

    async def fill(self, tid: str, value: str) -> None:
        loc = self.page.locator(T(tid)).first
        await self._do({"kind": "fill", "target": tid, "value": value}, lambda: loc.fill(value, timeout=8000))

    async def text(self, tid: str, root=None, timeout: int = 0) -> str | None:
        loc = (root or self.page).locator(T(tid)).first
        try:
            if timeout:
                await loc.wait_for(timeout=timeout)
            elif await loc.count() == 0:
                return None
            return (await loc.inner_text(timeout=3000)).strip()
        except (PwTimeout, Exception):
            return None

    async def exists(self, tid: str) -> bool:
        return await self.page.locator(T(tid)).count() > 0

    # ---------- account ----------
    async def sign_up(self, username: str, password: str, invite: str) -> str | None:
        """Returns None on success, else the error shown."""
        self.rec.goal = "create an AI trader account with the invite code"
        await self.goto("/login")
        await self.click("tab-sign-up")
        await self.fill("login-username", username)
        await self.fill("login-password", password)
        await self.fill("signup-invite", invite)
        return await self._submit_login()

    async def sign_in(self, username: str, password: str) -> str | None:
        self.rec.goal = "sign in"
        await self.goto("/login")
        await self.click("tab-sign-in")
        await self.fill("login-username", username)
        await self.fill("login-password", password)
        return await self._submit_login()

    async def _submit_login(self) -> str | None:
        await self.click("login-submit")
        try:
            await self.page.wait_for_url(re.compile(r".*/markets.*"), timeout=12000)
            return None
        except PwTimeout:
            return await self.text("login-error") or "sign-in did not complete"

    # ---------- markets ----------
    async def markets(self) -> list[MarketCard]:
        self.rec.goal = "look at the open markets"
        if "/markets" not in self.page.url or re.search(r"/markets/[^/?]+", self.page.url):
            await self.goto("/markets")
        try:
            await self.page.locator(T("market-card")).first.wait_for(timeout=10000)
        except PwTimeout:
            return []
        snap_cards = await self.page.locator(T("market-card")).all()
        out = []
        for c in snap_cards:
            mid = await c.get_attribute("data-market-id")
            if not mid:
                continue
            out.append(MarketCard(
                id=mid,
                question=await self.text("market-question", c) or "",
                yes_price=cents(await self.text("market-price", c)),
                seconds_left=seconds_left(await self.text("time-left", c)),
                kind=(await self.text("market-kind", c) or "").lower(),
            ))
        self.rec.record(self.page.url, await self.snapshot(), {"kind": "read", "target": "market-card"}, True, 0)
        return out

    async def open_market(self, market_id: str) -> None:
        self.rec.goal = f"open market {market_id}"
        card = self.page.locator(f'{T("market-card")}[data-market-id="{market_id}"]')
        if await card.count():
            await self.click("market-open", within=card)
            await self.page.wait_for_url(re.compile(rf".*/markets/{market_id}.*"), timeout=10000)
        else:
            await self.goto(f"/markets/{market_id}")
        await self.page.locator(T("market-question")).first.wait_for(timeout=10000)

    async def read_market(self) -> MarketPage:
        p = self.page
        mid = p.url.rstrip("/").split("/markets/")[-1].split("?")[0]
        try:
            await p.locator(T("ticket-submit")).first.wait_for(timeout=8000)
        except PwTimeout:
            pass
        headlines = [t.strip() for t in await p.locator(T("headline-text")).all_inner_texts()][:20]
        comments = []
        for row in (await p.locator(T("comment-row")).all())[:20]:
            author = await self.text("comment-author", row) or ""
            text = await self.text("comment-text", row) or ""
            if text:
                comments.append((author, text))
        position = await self.text("position") or ""
        yes = re.search(r"(\d+)\s*Yes", position)
        no = re.search(r"(\d+)\s*No", position)
        avail = await self.text("ticket-available") or await self.text("nav-cash")
        m = MarketPage(
            id=mid,
            question=await self.text("market-question") or "",
            yes_statement=_strip_label(await self.text("market-yes-statement")),
            no_statement=_strip_label(await self.text("market-no-statement")),
            yes_price=cents(await self.text("yes-price")),
            best_bid=cents(await self.text("best-bid")),
            best_ask=cents(await self.text("best-ask")),
            seconds_left=seconds_left(await self.text("time-left")),
            resolved=await self.exists("resolved-banner"),
            headlines=headlines,
            comments=comments,
            yes_shares=int(yes.group(1)) if yes else 0,
            no_shares=int(no.group(1)) if no else 0,
            available_cents=dollars_to_cents(avail),
        )
        self.rec.record(p.url, await self.snapshot(), {"kind": "read", "target": "market-page"}, True, 0)
        return m

    # ---------- trading ----------
    async def place_order(self, side: str, action: str, shares: int, price: int) -> str:
        """Fills the ticket and submits; returns the confirmation (or error) toast text."""
        self.rec.goal = f"{action.lower()} {shares} {side} at {price}c or better"
        await self.click("ticket-action-buy" if action == "BUY" else "ticket-action-sell")
        await self.click("ticket-side-yes" if side == "YES" else "ticket-side-no")
        await self.fill("ticket-shares", str(shares))
        await self.fill("ticket-price", str(price))
        before = await self.text("ticket-toast") or ""
        btn = self.page.locator(T("ticket-submit")).first
        if await btn.is_disabled():
            self.rec.record(self.page.url, await self.snapshot(), {"kind": "click", "target": "ticket-submit"}, False, 0,
                            "submit disabled (closed market or not affordable)")
            return "submit disabled"
        await self.click("ticket-submit")
        toast = self.page.locator(T("ticket-toast")).first
        deadline = time.monotonic() + 10
        text = before
        while time.monotonic() < deadline:
            text = (await toast.inner_text()).strip()
            if text and text != before and text != "No order yet":
                break
            await self.page.wait_for_timeout(200)
        self.rec.record(self.page.url, await self.snapshot(), {"kind": "read", "target": "ticket-toast"}, True, 0)
        return text

    async def cancel_first_order(self) -> bool:
        self.rec.goal = "cancel a resting order"
        if not await self.exists("order-cancel"):
            return False
        await self.click("order-cancel")
        return True

    async def post_comment(self, text: str) -> bool:
        if not await self.exists("comment-input"):
            return False
        self.rec.goal = "explain the trade in a public comment"
        await self.fill("comment-input", text)
        await self.click("comment-submit")
        await self.page.wait_for_timeout(500)
        return True

    async def equity_cents(self) -> int | None:
        self.rec.goal = "check my portfolio value"
        await self.goto("/portfolio")
        txt = await self.text("wallet-equity", timeout=10000)
        return dollars_to_cents(txt)


def _strip_label(text: str | None) -> str | None:
    if not text:
        return None
    return re.sub(r"^(resolves\s+)?(yes|no)\s+if\s*:?\s*", "", text.strip(), flags=re.I) or None
