from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import replace
import logging
import os
import threading

from env_loader import load_env
from classifier import classify_with_groq
from config import PREFERENCES, Preferences
from filter import stage1_filter
from notifier import (
    TelegramConfig, format_hackathon_message, load_telegram_config,
    send_summary, send_telegram_message,
)
from scraper import Hackathon, fetch_open_hackathons
from state import load_seen, save_seen, mark_seen, cleanup_seen
from user_prefs import get_user_preferences

logger = logging.getLogger(__name__)
SEEN_PATH = os.environ.get("SEEN_PATH", "seen.json")
# Render runs the timer and interactive checks in separate threads.
_SCAN_LOCK = threading.Lock()


def _should_use_llm() -> bool:
    return bool(os.environ.get("GROQ_API_KEY", "").strip()) and (
        os.environ.get("USE_LLM", "1").strip().lower() not in ("0", "false", "no")
    )


def run_once(
    prefs: Preferences | None = None, *,
    telegram_config: TelegramConfig | None = None,
    include_seen: bool = False,
    max_results: int | None = None,
    dry_run: bool = False,
) -> int:
    """Timer scans send new alerts; interactive scans can show current matches.

    Dry runs never send messages or persist notification state.
    """
    with _SCAN_LOCK:
        return _run_once(prefs, telegram_config, include_seen, max_results, dry_run)


def _run_once(prefs, telegram_config, include_seen, max_results, dry_run) -> int:
    load_env()
    tg = telegram_config or load_telegram_config()
    if prefs is None:
        prefs = get_user_preferences(tg.chat_id)[0] if tg else PREFERENCES

    logger.info("Starting Unstop hackathon scan...")
    hacks = fetch_open_hackathons()  # Fetch errors are never zero-event results.
    logger.info("Fetched %d hackathons from Unstop", len(hacks))
    state = load_seen(SEEN_PATH)
    cleanup_seen(state)

    matches: list[Hackathon] = []
    rejected: Counter[str] = Counter()
    needs_review = 0
    for h in hacks:
        s1 = stage1_filter(h, prefs)
        if s1.decision == "fail":
            rejected[s1.reason] += 1
            continue
        if s1.decision == "ambiguous":
            if not _should_use_llm():
                needs_review += 1
                continue
            dec = classify_with_groq(h)
            if not dec.is_relevant:
                needs_review += 1
                continue
            if dec.mode_detected and dec.mode_detected != "unknown":
                h = replace(h, mode=dec.mode_detected.strip().lower())
                if stage1_filter(h, prefs).decision == "fail":
                    rejected["Classified mode does not match preferences"] += 1
                    continue
        matches.append(h)

    new_items = [h for h in matches if h.url not in state.seen_urls]
    existing = [h for h in matches if h.url in state.seen_urls]
    display = new_items + existing if include_seen else new_items
    if max_results is not None:
        display = display[:max(0, max_results)]
    logger.info(
        "Scan: fetched=%d matching=%d new=%d already_notified=%d needs_review=%d",
        len(hacks), len(matches), len(new_items), len(existing), needs_review,
    )
    if rejected:
        logger.info("Filter rejections: %s", dict(rejected))
    for h in display:
        logger.info("Match: %s | %s", h.title, h.url)

    if dry_run:
        logger.info("Dry run: no Telegram messages sent and no notification state changed")
        return 0
    if tg is None:
        logger.error("Missing TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID; nothing sent or marked notified. Use --dry-run to inspect matches.")
        return 1

    if not send_summary(
        tg, len(new_items), fetched_count=len(hacks), matched_count=len(matches),
        already_seen_count=len(existing), review_count=needs_review, shown_count=len(display),
    ):
        logger.error("Could not deliver scan summary; all alerts remain retryable")
        return 1

    sent = 0
    for h in display:
        if send_telegram_message(tg, format_hackathon_message(h)):
            mark_seen(state, h.url)
            # Persist each confirmed delivery before attempting the next.
            save_seen(SEEN_PATH, state)
            sent += 1
    logger.info("Done. Delivered: %d. Matching: %d. Total notified: %d", sent, len(matches), len(state.seen_urls))
    return 0 if sent == len(display) else 1


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    parser = argparse.ArgumentParser(description="Scan Unstop and report matching/new counts.")
    parser.add_argument("--dry-run", action="store_true", help="Print matches without sending messages or changing seen.json")
    args = parser.parse_args()
    raise SystemExit(run_once(dry_run=args.dry_run))
