import unittest
from unittest.mock import Mock, patch

import requests
import scraper
from config import PREFERENCES
from dataclasses import replace
from filter import stage1_filter


class ScraperRegressionTests(unittest.TestCase):
    def test_eligibility_labels_are_not_lost_when_only_skills_are_present(self):
        h = scraper._hackathon_from_unstop_api({
            "title": "Campus Sprint", "type": "hackathons", "region": "online",
            "seo_url": "/hackathons/campus-123", "status": "LIVE", "isPaid": False,
            "required_skills": [{"skill": "Python"}],
            "filters": [{"name": "Engineering Students", "type": "eligible"}],
        })
        self.assertIn("Engineering Students", h.tags)
        self.assertEqual(h.url, "https://unstop.com/hackathons/campus-123")
        self.assertEqual(stage1_filter(h, replace(PREFERENCES, domain="Engineering")).decision, "pass")

    def test_first_page_network_failure_is_not_reported_as_empty_success(self):
        session = Mock()
        session.get.side_effect = requests.Timeout("connection timed out")
        with patch.object(scraper.requests, "Session", return_value=session):
            with self.assertRaises(requests.Timeout):
                scraper._fetch_from_unstop_public_api(1, 1)

    def test_valid_empty_api_listing_does_not_trigger_fallbacks(self):
        with patch.object(scraper, "_fetch_from_unstop_public_api", return_value=[]), patch.object(scraper, "_fetch_from_unstop_rendered") as fallback:
            self.assertEqual(scraper.fetch_open_hackathons(1), [])
            fallback.assert_not_called()

    def test_all_sources_failing_raises_fetch_error(self):
        with patch.object(scraper, "_fetch_from_unstop_public_api", side_effect=requests.Timeout), patch.object(scraper, "_fetch_from_unstop_rendered", return_value=[]), patch.object(scraper, "_fetch_from_api_site", return_value=[]), patch.object(scraper, "_fetch_from_old_api", return_value=[]):
            with self.assertRaises(scraper.ScrapeError):
                scraper.fetch_open_hackathons(1)


if __name__ == "__main__":
    unittest.main()
