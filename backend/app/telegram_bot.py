"""Telegram bot for ALPHAINTEL AI — long-polling front door to the API."""

from __future__ import annotations

import asyncio
import html
import logging
import os
import re
from typing import Any

import httpx

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [telegram] %(message)s",
)
logger = logging.getLogger("telegram_bot")
# Avoid logging full bot token URLs
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

TOKEN = (os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
API_BASE = (os.getenv("TELEGRAM_API_BASE") or "http://api:8000").rstrip("/")
TG = f"https://api.telegram.org/bot{TOKEN}"
# Windows Docker / corporate SSL often breaks Telegram cert verify
TG_VERIFY = (os.getenv("TELEGRAM_SSL_VERIFY") or "false").lower() in ("1", "true", "yes")
# Optional: http://user:pass@host:port or socks5://host:1080 (if antivirus blocks Telegram)
TG_PROXY = (os.getenv("TELEGRAM_PROXY") or "").strip() or None

# Last symbol per chat for short follow-ups
_LAST_SYMBOL: dict[int, str] = {}

HELP = """\
<b>AlphaIntelAI</b> — AI-powered financial due diligence

<b>Use ONE command at a time</b>

/quote ADANIPOWER — live price
/ask ADANIPOWER what about debt?
/verdict ADANIPOWER — AI Buy / Hold / Sell
/ipo Caliber Mining — IPO subscribe / avoid + size
/prep ADANIPOWER — download data (only if missing)
/compare INFY TCS — multi-company
/help — this message

IPO tip: <code>/ipo CompanyName 100000 moderate</code>
(capital ₹ + risk: conservative|moderate|aggressive)

❌ Wrong: <code>/quote ADANIPOWER ask debt</code>
✅ Right: <code>/ask ADANIPOWER what about debt?</code>
"""


def _esc(s: Any) -> str:
    return html.escape(str(s) if s is not None else "—")


def _tg_client(timeout: float = 60) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=timeout, verify=TG_VERIFY, proxy=TG_PROXY)


async def tg_call(method: str, **payload: Any) -> dict:
    async with _tg_client(60) as client:
        r = await client.post(f"{TG}/{method}", json=payload)
        if r.status_code >= 400 or not (r.text or "").strip().startswith("{"):
            head = (r.text or "")[:180].replace("\n", " ")
            raise RuntimeError(
                f"Telegram HTTP {r.status_code}: {head}. "
                "If you see Application Control / blocked, allowlist api.telegram.org "
                "in antivirus/firewall, or set TELEGRAM_PROXY in .env"
            )
        data = r.json()
        if not data.get("ok"):
            logger.warning("Telegram %s failed: %s", method, data)
        return data


async def send_message(chat_id: int, text: str, *, parse_mode: str = "HTML") -> None:
    # Telegram limit ~4096; keep buffer
    chunk = text
    while chunk:
        part, chunk = chunk[:3900], chunk[3900:]
        await tg_call(
            "sendMessage",
            chat_id=chat_id,
            text=part,
            parse_mode=parse_mode,
            disable_web_page_preview=True,
        )


async def api_request(
    method: str,
    path: str,
    *,
    json_body: dict | None = None,
    params: dict | None = None,
    timeout: float = 120,
) -> tuple[int, Any]:
    url = f"{API_BASE}{path}"
    async with httpx.AsyncClient(timeout=timeout) as client:
        r = await client.request(method, url, json=json_body, params=params)
        try:
            body = r.json()
        except Exception:
            body = {"detail": r.text[:500]}
        return r.status_code, body


def _detail(body: Any) -> str:
    if isinstance(body, dict):
        d = body.get("detail")
        if isinstance(d, str):
            return d
        if d is not None:
            return str(d)
    return str(body)[:400]


async def resolve_symbol(raw: str) -> tuple[str, str] | None:
    q = (raw or "").strip()
    if not q:
        return None
    # Users often type "/verdict INFY BUY" — only the first ticker token counts.
    first = q.split()[0]
    # Strip bot command mentions like /verdict@Alpha_Assitant_bot
    if first.startswith("/"):
        parts = q.split(maxsplit=1)
        first = parts[1].split()[0] if len(parts) > 1 else ""
    first = first.strip().strip(",")
    if not first:
        return None
    # Ignore accidental recommendation words glued/typed after the ticker
    if first.upper() in {"BUY", "HOLD", "SELL", "BUYHOLDSELL"}:
        return None

    status, body = await api_request("GET", "/api/companies/resolve", params={"q": first})
    if status == 200 and isinstance(body, dict) and body.get("symbol"):
        return str(body["symbol"]).upper(), str(body.get("name") or body["symbol"])
    # fallback: ticker-only chars from the first token (not the whole sentence)
    sym = re.sub(r"[^A-Za-z0-9]", "", first).upper()
    if not sym or sym in {"BUY", "HOLD", "SELL", "BUYHOLDSELL"}:
        return None
    return sym, sym


async def cmd_start(chat_id: int) -> None:
    await send_message(chat_id, HELP)


async def cmd_quote(chat_id: int, raw: str) -> None:
    resolved = await resolve_symbol(raw)
    if not resolved:
        await send_message(chat_id, "Usage: /quote INFY")
        return
    sym, name = resolved
    _LAST_SYMBOL[chat_id] = sym
    status, body = await api_request("GET", f"/api/companies/{sym}/quote/live")
    if status != 200:
        await send_message(chat_id, f"Quote failed for <b>{_esc(sym)}</b>: {_esc(_detail(body))}")
        return
    cmp_ = body.get("cmp")
    ch = body.get("change")
    pct = body.get("change_pct")
    src = body.get("source") or ""
    state = body.get("market_state") or ""
    arrow = "🟢" if (pct or 0) > 0 else "🔴" if (pct or 0) < 0 else "⚪"
    lines = [
        f"<b>{_esc(sym)}</b> — {_esc(name)}",
        f"CMP: <b>₹{_esc(cmp_)}</b> {arrow}",
    ]
    if pct is not None:
        sign = "+" if pct > 0 else ""
        lines.append(f"Change: {sign}{_esc(round(pct, 2))}% ({_esc(ch)})")
    if src or state:
        lines.append(f"<i>{_esc(src)} · {_esc(state)}</i>")
    await send_message(chat_id, "\n".join(lines))


async def cmd_verdict(chat_id: int, raw: str, *, force: bool = False) -> None:
    raw = (raw or "").strip()
    if not raw:
        last = _LAST_SYMBOL.get(chat_id)
        if last:
            raw = last
        else:
            await send_message(chat_id, "Usage: /verdict ADANIPOWER")
            return
    resolved = await resolve_symbol(raw)
    if not resolved:
        await send_message(chat_id, "Usage: /verdict ADANIPOWER")
        return
    sym, name = resolved
    _LAST_SYMBOL[chat_id] = sym

    if not force:
        st, report = await api_request("GET", f"/api/companies/{sym}/report")
        if st == 200 and isinstance(report, dict) and report.get("rating"):
            await _send_verdict_card(chat_id, sym, name, report)
            await send_message(
                chat_id,
                "Cached verdict shown. Send <code>/verdict_refresh " + _esc(sym) + "</code> to re-run AI.",
            )
            return

    await send_message(
        chat_id,
        f"⏳ Running AI Buy/Hold/Sell for <b>{_esc(sym)}</b>…\nThis can take 1–3 minutes.",
    )
    st, body = await api_request(
        "POST",
        f"/api/companies/{sym}/analyze",
        timeout=300,
    )
    if st != 200:
        await send_message(chat_id, f"Verdict failed: {_esc(_detail(body))}")
        return
    st2, report = await api_request("GET", f"/api/companies/{sym}/report")
    if st2 == 200:
        await _send_verdict_card(chat_id, sym, name, report)
    else:
        rec = body.get("recommendation") if isinstance(body, dict) else None
        await send_message(chat_id, f"<b>{_esc(sym)}</b> → <b>{_esc(rec or 'DONE')}</b>")


async def _send_verdict_card(chat_id: int, sym: str, name: str, report: dict) -> None:
    rating = str(report.get("rating") or report.get("content", {}).get("rating") or "HOLD").upper()
    emoji = {"BUY": "🟢 BUY", "SELL": "🔴 SELL", "HOLD": "🟡 HOLD"}.get(rating, rating)
    cmp_ = report.get("cmp")
    sections = (report.get("content") or {}).get("sections") or {}
    risk = str(sections.get("risks_and_recommendation") or "")[:1200]

    # Try pull rationale from JSON blob inside risk text
    rationale = risk
    m = re.search(r"\{[\s\S]*\}", risk)
    if m:
        try:
            import json

            data = json.loads(m.group(0))
            if data.get("rationale"):
                rationale = str(data["rationale"])
            risks = data.get("risks") or []
            if risks:
                risk_lines = []
                for r in risks[:5]:
                    risk_lines.append(
                        f"• [{_esc(r.get('severity', '?'))}] {_esc(r.get('risk', r))}"
                    )
                rationale = (rationale[:600] + "\n\n<b>Risks</b>\n" + "\n".join(risk_lines)).strip()
        except Exception:
            pass

    text = (
        f"<b>{_esc(sym)}</b> — {_esc(name)}\n"
        f"Verdict: <b>{emoji}</b>\n"
        f"CMP: ₹{_esc(cmp_)}\n\n"
        f"{_esc(rationale[:1500])}"
    )
    await send_message(chat_id, text)


async def cmd_ask(chat_id: int, rest: str) -> None:
    parts = rest.strip().split(maxsplit=1)
    if len(parts) < 2:
        # use last symbol
        sym = _LAST_SYMBOL.get(chat_id)
        if sym and rest.strip():
            question = rest.strip()
        else:
            await send_message(chat_id, "Usage: /ask INFY what drove revenue?")
            return
    else:
        resolved = await resolve_symbol(parts[0])
        if not resolved:
            await send_message(chat_id, "Could not resolve company.")
            return
        sym = resolved[0]
        question = parts[1]
        _LAST_SYMBOL[chat_id] = sym

    await send_message(chat_id, f"🤔 Asking about <b>{_esc(sym)}</b>…")
    st, body = await api_request(
        "POST",
        "/api/chat",
        json_body={"symbol": sym, "question": question},
        timeout=180,
    )
    if st != 200:
        await send_message(chat_id, f"Chat failed: {_esc(_detail(body))}")
        return
    answer = body.get("answer") if isinstance(body, dict) else str(body)
    # Strip heavy markdown pipes for Telegram readability
    clean = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", str(answer or ""))
    clean = clean.replace("|", " · ")
    await send_message(chat_id, f"<b>{_esc(sym)}</b>\n{clean[:3500]}")


async def cmd_compare(chat_id: int, rest: str) -> None:
    tokens = rest.strip().split()
    if len(tokens) < 2:
        await send_message(chat_id, "Usage: /compare INFY TCS [optional question]")
        return
    syms: list[str] = []
    q_parts: list[str] = []
    for t in tokens:
        if len(syms) < 5 and re.match(r"^[A-Za-z][A-Za-z0-9.\-]{0,20}$", t) and not q_parts:
            resolved = await resolve_symbol(t)
            if resolved:
                syms.append(resolved[0])
                continue
        q_parts.append(t)
    if len(syms) < 2:
        await send_message(chat_id, "Need at least two company symbols.")
        return
    question = " ".join(q_parts).strip() or "Compare net profit (PAT) and sales for the last 5 years. Use a markdown table."
    await send_message(chat_id, f"📊 Comparing <b>{_esc(', '.join(syms))}</b>…")
    st, body = await api_request(
        "POST",
        "/api/chat/compare",
        json_body={"symbols": syms, "question": question},
        timeout=180,
    )
    if st != 200:
        await send_message(chat_id, f"Compare failed: {_esc(_detail(body))}")
        return
    answer = body.get("answer") if isinstance(body, dict) else str(body)
    clean = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", str(answer or ""))
    clean = clean.replace("|", " · ")
    await send_message(chat_id, clean[:3500])


async def cmd_prep(chat_id: int, raw: str) -> None:
    resolved = await resolve_symbol(raw)
    if not resolved:
        await send_message(chat_id, "Usage: /prep ADANIPOWER")
        return
    sym, name = resolved
    _LAST_SYMBOL[chat_id] = sym

    # If already usable, don't make the user wait again
    st0, status0 = await api_request("GET", f"/api/companies/{sym}/pipeline/status")
    if st0 == 200 and isinstance(status0, dict) and status0.get("ready_for_chat"):
        chunks = ((status0.get("counts") or {}).get("chunks")) or 0
        await send_message(
            chat_id,
            f"✅ <b>{_esc(sym)}</b> ({_esc(name)}) is already ready"
            + (f" ({chunks} chunks)." if chunks else ".")
            + "\nTry:\n"
            + f"<code>/quote {_esc(sym)}</code>\n"
            + f"<code>/ask {_esc(sym)} what about debt?</code>\n"
            + f"<code>/verdict {_esc(sym)}</code>",
        )
        return

    await send_message(chat_id, f"⚙️ Preparing <b>{_esc(sym)}</b> ({_esc(name)})…")
    st, body = await api_request(
        "POST",
        f"/api/companies/{sym}/pipeline/run",
        params={"skip_analyze": "true", "force": "false"},
        timeout=30,
    )
    if st not in (200, 202) or not isinstance(body, dict):
        await send_message(chat_id, f"Prep start failed: {_esc(_detail(body))}")
        return

    job_id = body.get("job_id")
    if body.get("status") == "cached":
        await send_message(chat_id, f"✅ <b>{_esc(sym)}</b> already ready (cache).")
        return

    for _ in range(200):  # ~10 min for large scrapes/ingests
        await asyncio.sleep(3)
        # Prefer authoritative ready flag (covers cache / resumed jobs)
        st2, status = await api_request("GET", f"/api/companies/{sym}/pipeline/status")
        if st2 == 200 and isinstance(status, dict) and status.get("ready_for_chat"):
            chunks = ((status.get("counts") or {}).get("chunks")) or 0
            await send_message(
                chat_id,
                f"✅ <b>{_esc(sym)}</b> ready for chat"
                + (f" ({chunks} chunks)." if chunks else "."),
            )
            return

        if job_id:
            stj, job = await api_request("GET", f"/api/pipeline/jobs/{job_id}")
            if stj == 200 and isinstance(job, dict):
                jstatus = job.get("status")
                msg = job.get("message") or job.get("stage") or jstatus
                if jstatus in ("completed", "cached"):
                    await send_message(chat_id, f"✅ <b>{_esc(sym)}</b> ready.\n{_esc(msg)}")
                    return
                if jstatus == "failed":
                    await send_message(chat_id, f"❌ Prep failed: {_esc(job.get('error') or msg)}")
                    return
                # Progress only when % moves (avoid spamming Telegram)
                pct = float(job.get("percent") or 0)
                prev = getattr(cmd_prep, "_last_pct", {}).get(sym)
                if prev is None:
                    cmd_prep._last_pct = getattr(cmd_prep, "_last_pct", {})
                if prev is None or abs(pct - float(prev)) >= 5 or _ % 20 == 0:
                    cmd_prep._last_pct[sym] = pct
                    if msg:
                        await send_message(
                            chat_id,
                            f"…still working on <b>{_esc(sym)}</b>: {_esc(msg)}"
                            + (f" ({pct:.0f}%)" if pct else ""),
                        )

    # Timed out waiting — check if usable anyway
    st3, status3 = await api_request("GET", f"/api/companies/{sym}/pipeline/status")
    if st3 == 200 and isinstance(status3, dict) and status3.get("ready_for_chat"):
        await send_message(chat_id, f"✅ <b>{_esc(sym)}</b> is ready now — try /quote {_esc(sym)}")
        return
    await send_message(
        chat_id,
        f"⏱️ Prep for <b>{_esc(sym)}</b> is still running in the background.\n"
        f"Wait a bit, then try:\n"
        f"<code>/quote {_esc(sym)}</code>\n"
        f"or run <code>/prep {_esc(sym)}</code> again to check status.",
    )


async def cmd_ipo(chat_id: int, rest: str) -> None:
    rest = (rest or "").strip()
    if not rest:
        # list a few recent IPOs
        st, body = await api_request("GET", "/api/ipo/list", params={"kind": "recent", "limit": 8})
        if st != 200:
            await send_message(chat_id, f"IPO list failed: {_esc(_detail(body))}")
            return
        lines = ["<b>Recent IPOs</b> (Screener)"]
        for row in (body.get("ipos") or [])[:8]:
            name = row.get("name") or "—"
            price = row.get("ipo_price") or "—"
            ch = row.get("listing_gain_pct")
            gain = f" · {ch:+.0f}%" if isinstance(ch, (int, float)) else ""
            lines.append(f"• {_esc(name)} @ ₹{_esc(price)}{gain}")
        lines.append("\nAnalyze one: <code>/ipo Company Name 100000 moderate</code>")
        await send_message(chat_id, "\n".join(lines))
        return

    tokens = rest.split()
    capital = 100000.0
    risk = "moderate"
    name_parts: list[str] = []
    for t in tokens:
        low = t.lower()
        if low in {"conservative", "moderate", "aggressive"}:
            risk = low
            continue
        if re.fullmatch(r"\d+(\.\d+)?", t):
            try:
                capital = float(t)
            except ValueError:
                pass
            continue
        name_parts.append(t)
    query = " ".join(name_parts).strip()
    if not query:
        await send_message(chat_id, "Usage: /ipo CompanyName [capital] [risk]")
        return

    await send_message(
        chat_id,
        f"📄 IPO desk analyzing <b>{_esc(query)}</b>…\n"
        f"Capital ₹{_esc(f'{capital:,.0f}')} · risk {_esc(risk)}",
    )
    st, body = await api_request(
        "POST",
        "/api/ipo/analyze",
        json_body={"query": query, "capital_inr": capital, "risk": risk},
        timeout=180,
    )
    if st != 200:
        await send_message(chat_id, f"IPO analysis failed: {_esc(_detail(body))}")
        return

    a = (body.get("analysis") or {}) if isinstance(body, dict) else {}
    s = (body.get("sizing") or {}) if isinstance(body, dict) else {}
    action = str(a.get("action") or "WAIT")
    emoji = {"SUBSCRIBE": "🟢", "AVOID": "🔴", "WAIT": "🟡"}.get(action, "🟡")
    news = a.get("news_takeaways") or []
    news_txt = "\n".join(f"• {_esc(n)}" for n in news[:5]) or "• (limited headlines)"

    text = (
        f"{emoji} <b>{_esc(action)}</b> — {_esc(a.get('one_liner') or '')}\n"
        f"Confidence: {_esc(a.get('confidence'))}/100\n\n"
        f"<b>Company situation</b>\n{_esc(a.get('company_situation') or '—')}\n\n"
        f"<b>News</b>\n{news_txt}\n\n"
        f"<b>How much?</b>\n"
        f"{_esc(s.get('suggestion_text') or a.get('quantity_rationale') or '—')}\n"
        f"Allocation: {_esc(s.get('allocation_pct'))}% of ₹{_esc(f'{capital:,.0f}')}\n\n"
        f"<i>{_esc(body.get('disclaimer') or 'Not investment advice.')}</i>"
    )
    await send_message(chat_id, text)


async def handle_text(chat_id: int, text: str) -> None:
    text = text.strip()
    if not text:
        return

    if text.startswith("/"):
        await send_message(chat_id, "Unknown command. Try /help")
        return

    # Natural: "ask adani power about debt" / "adani power debt"
    low = text.lower()
    ask_match = re.match(
        r"^(?:ask\s+)?(.+?)\s+(?:about\s+)?(debt|borrowings?|pat|profit|revenue|sales|pe|roce|roe)\b(.*)$",
        text,
        flags=re.I,
    )
    if ask_match:
        company_raw = ask_match.group(1).strip()
        topic = ask_match.group(2).strip()
        extra = (ask_match.group(3) or "").strip()
        resolved = await resolve_symbol(company_raw)
        if resolved:
            question = f"What about {topic}? {extra}".strip()
            await cmd_ask(chat_id, f"{resolved[0]} {question}")
            return

    # If looks like a ticker only
    if re.fullmatch(r"[A-Za-z][A-Za-z0-9.\-]{0,15}", text):
        await cmd_quote(chat_id, text)
        return

    # Follow-up question with last symbol
    sym = _LAST_SYMBOL.get(chat_id)
    if sym:
        await cmd_ask(chat_id, f"{sym} {text}")
        return

    await send_message(
        chat_id,
        "Send a ticker (e.g. <code>ADANIPOWER</code>) or:\n"
        "<code>/ask ADANIPOWER what about debt?</code>\n\n" + HELP,
    )


async def handle_update(update: dict) -> None:
    msg = update.get("message") or update.get("edited_message")
    if not msg:
        return
    chat_id = msg["chat"]["id"]
    text = (msg.get("text") or "").strip()
    if not text:
        return

    try:
        if text.startswith("/start") or text.startswith("/help"):
            await cmd_start(chat_id)
        elif text.startswith("/quote"):
            await cmd_quote(chat_id, text[len("/quote") :].strip())
        elif text.startswith("/verdict_refresh"):
            await cmd_verdict(chat_id, text[len("/verdict_refresh") :].strip(), force=True)
        elif text.startswith("/verdict"):
            await cmd_verdict(chat_id, text[len("/verdict") :].strip())
        elif text.startswith("/ask"):
            await cmd_ask(chat_id, text[len("/ask") :].strip())
        elif text.startswith("/compare"):
            await cmd_compare(chat_id, text[len("/compare") :].strip())
        elif text.startswith("/prep"):
            await cmd_prep(chat_id, text[len("/prep") :].strip())
        elif text.startswith("/ipo"):
            await cmd_ipo(chat_id, text[len("/ipo") :].strip())
        else:
            await handle_text(chat_id, text)
    except Exception as exc:
        logger.exception("Handler error")
        await send_message(chat_id, f"Something went wrong: {_esc(exc)}")


async def register_commands() -> None:
    await tg_call(
        "setMyCommands",
        commands=[
            {"command": "quote", "description": "Live CMP for a stock"},
            {"command": "verdict", "description": "AI Buy / Hold / Sell"},
            {"command": "ask", "description": "Ask about a company"},
            {"command": "compare", "description": "Compare 2+ companies"},
            {"command": "ipo", "description": "IPO subscribe/avoid + size"},
            {"command": "prep", "description": "Prepare / ingest company data"},
            {"command": "help", "description": "Show help"},
        ],
    )


async def run_polling() -> None:
    if not TOKEN:
        raise SystemExit("TELEGRAM_BOT_TOKEN is missing in environment")

    # Retry getMe — antivirus may briefly block on boot
    last_err: Exception | None = None
    for attempt in range(1, 8):
        try:
            me = await tg_call("getMe")
            if not me.get("ok"):
                raise RuntimeError(f"Invalid Telegram token response: {me}")
            username = me["result"].get("username")
            logger.info("Bot online as @%s — API base %s", username, API_BASE)
            break
        except Exception as exc:
            last_err = exc
            logger.warning("getMe attempt %s/7 failed: %s", attempt, exc)
            await asyncio.sleep(5 * attempt)
    else:
        raise SystemExit(
            f"Cannot reach Telegram API ({last_err}). "
            "Allow api.telegram.org in antivirus Application Control, "
            "or add TELEGRAM_PROXY=... to .env and recreate telegram-bot."
        )

    await register_commands()

    offset = 0
    while True:
        try:
            async with _tg_client(50) as client:
                r = await client.get(
                    f"{TG}/getUpdates",
                    params={"timeout": 40, "offset": offset},
                )
                if r.status_code >= 400 or not (r.text or "").strip().startswith("{"):
                    logger.error(
                        "getUpdates blocked (HTTP %s). Allowlist api.telegram.org or set TELEGRAM_PROXY.",
                        r.status_code,
                    )
                    await asyncio.sleep(15)
                    continue
                data = r.json()
            if not data.get("ok"):
                logger.warning("getUpdates error: %s", data)
                await asyncio.sleep(3)
                continue
            for upd in data.get("result") or []:
                offset = max(offset, int(upd["update_id"]) + 1)
                await handle_update(upd)
        except httpx.TimeoutException:
            continue
        except Exception:
            logger.exception("Polling loop error")
            await asyncio.sleep(5)


def main() -> None:
    asyncio.run(run_polling())


if __name__ == "__main__":
    main()
