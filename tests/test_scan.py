from dataclasses import replace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import main
from config import PREFERENCES
from filter import stage1_filter
from notifier import TelegramConfig
from scraper import Hackathon
from state import load_seen, mark_seen, save_seen


def event(**changes):
    return replace(Hackathon(
        title="Campus Hackathon", description="Build something useful.",
        mode="online", location="Pune", deadline="2026-12-31",
        url="https://unstop.com/hackathons/campus-123", status="live",
        fee_type="free", tags=["Problem Solving", "Python"],
    ), **changes)


class FilterRegressionTests(unittest.TestCase):
    def test_default_any_filters_accept_tagged_hackathon(self):
        self.assertEqual(stage1_filter(event(), PREFERENCES).decision, "pass")

    def test_user_selections_are_case_insensitive(self):
        prefs = replace(PREFERENCES, preferred_mode=" Online ", paid_filter="FREE",
                        status_filter="Live", domain=" ANY ", category="aNy")
        self.assertEqual(stage1_filter(event(), prefs).decision, "pass")

    def test_explicit_mode_is_still_respected(self):
        prefs = replace(PREFERENCES, preferred_mode="offline", domain="any", category="any")
        self.assertEqual(stage1_filter(event(), prefs).decision, "fail")

    def test_api_hackathon_does_not_require_keyword_in_title(self):
        h = event(title="Campus Sprint 2026", opportunity_type="hackathons")
        self.assertEqual(stage1_filter(h, PREFERENCES).decision, "pass")

    def test_custom_keyword_still_applies_to_confirmed_hackathon(self):
        h = event(title="Campus Sprint 2026", opportunity_type="hackathons")
        prefs = replace(PREFERENCES, include_keywords=["code"])
        self.assertEqual(stage1_filter(h, prefs).decision, "fail")


class DeliveryRegressionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "seen.json"
        self.patches = [
            patch.object(main, "SEEN_PATH", str(self.path)),
            patch.object(main, "load_env"),
            patch.object(main, "fetch_open_hackathons", return_value=[event()]),
            patch.object(main, "load_telegram_config", return_value=TelegramConfig("test-token", "123")),
            patch.object(main, "send_summary", return_value=True),
            patch.object(main, "send_telegram_message", return_value=True),
        ]
        self.mocks = [p.start() for p in self.patches]
        self.addCleanup(self.tmp.cleanup)
        for p in self.patches:
            self.addCleanup(p.stop)

    def test_dry_run_does_not_consume_or_send_events(self):
        main.run_once(PREFERENCES, dry_run=True)
        self.assertFalse(self.path.exists())
        self.mocks[-1].assert_not_called()
        self.mocks[-2].assert_not_called()

    def test_no_telegram_config_does_not_consume_events(self):
        self.mocks[3].return_value = None
        main.run_once(PREFERENCES)
        self.assertFalse(self.path.exists())

    def test_rejected_event_is_not_marked_notified(self):
        main.run_once(replace(PREFERENCES, preferred_mode="offline"))
        self.assertNotIn(event().url, load_seen(self.path).seen_urls)

    def test_failed_send_stays_retryable(self):
        self.mocks[-1].return_value = False
        main.run_once(PREFERENCES)
        self.assertNotIn(event().url, load_seen(self.path).seen_urls)

    def test_successful_send_is_deduplicated_next_scan(self):
        main.run_once(PREFERENCES)
        main.run_once(PREFERENCES)
        self.mocks[-1].assert_called_once()
        self.assertIn(event().url, load_seen(self.path).seen_urls)

    def test_manual_check_shows_existing_matches_instead_of_zero(self):
        state = load_seen(self.path)
        mark_seen(state, event().url)
        save_seen(self.path, state)
        main.run_once(PREFERENCES, include_seen=True, max_results=10)
        self.mocks[-1].assert_called_once()
        kwargs = self.mocks[-2].call_args.kwargs
        self.assertEqual(kwargs["matched_count"], 1)
        self.assertEqual(kwargs["already_seen_count"], 1)

    def test_failed_summary_does_not_mark_anything_delivered(self):
        self.mocks[-2].return_value = False
        self.assertEqual(main.run_once(PREFERENCES), 1)
        self.mocks[-1].assert_not_called()
        self.assertFalse(self.path.exists())

    def test_successful_delivery_survives_a_later_send_failure(self):
        second = event(url="https://unstop.com/hackathons/second-456")
        self.mocks[2].return_value = [event(), second]
        self.mocks[-1].side_effect = [True, False]
        self.assertEqual(main.run_once(PREFERENCES), 1)
        self.assertEqual(load_seen(self.path).seen_urls, {event().url})

    def test_legacy_seen_state_does_not_hide_unsent_events(self):
        self.path.write_text('{"seen_urls": ["' + event().url + '"]}', encoding="utf-8")
        main.run_once(PREFERENCES)
        self.mocks[-1].assert_called_once()

    def test_ambiguous_without_llm_is_not_consumed(self):
        self.mocks[2].return_value = [event(mode="unknown")]
        with patch.object(main, "_should_use_llm", return_value=False):
            main.run_once(replace(PREFERENCES, preferred_mode="online"))
        self.mocks[-1].assert_not_called()
        self.assertFalse(self.path.exists())

    def test_scheduled_scan_uses_saved_user_preferences(self):
        with patch.object(main, "get_user_preferences", return_value=(replace(PREFERENCES, preferred_mode="offline"), True)) as prefs:
            main.run_once()
        prefs.assert_called_once_with("123")
        self.mocks[-1].assert_not_called()


if __name__ == "__main__":
    unittest.main()
