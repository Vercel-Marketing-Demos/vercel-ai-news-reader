"""Offline regression: python backend/check_api.py.

"Tell me about this" with a fake database, reader, and LLM. No credentials or network needed;
install backend/requirements.txt.
"""

import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

import api

URL = "https://example.com/story"
STORY = {"id": "abc", "title": "A story", "source": "Example", "url": URL, "score": 80, "why": "Worth it"}
PAGE = {"title": "A story", "site": "Example", "text": "The article.", "image": None, "description": None, "author": None}


class ReadLinkChecks(unittest.TestCase):
    def setUp(self):
        self.answers = {"profile": [{"about": "AI news", "topics": []}], "scored": [], "slot": [{"links": 1}]}
        self.calls = []

        async def fetch_all(conn, query, *params):
            self.calls.append(query)
            if "from profile" in query:
                return self.answers["profile"]
            if "update articles" in query:
                return self.answers["scored"]
            if "added_days" in query:
                return self.answers["slot"]
            if "insert into articles" in query:
                return [{"id": "abc", "title": "A story", "source": "Example", "text": "The article.", "read": True}]
            return [STORY]

        conn = MagicMock(__aenter__=AsyncMock(), __aexit__=AsyncMock(return_value=False))
        self.read = AsyncMock(return_value=PAGE)
        self.judge = AsyncMock(return_value={"score": 80, "why": "Worth it"})
        self.save = AsyncMock()
        for mock in (
            patch.object(api, "connect", AsyncMock(return_value=conn)),
            patch.object(api, "fetch_all", fetch_all),
            patch.object(api, "read_article", self.read),
            patch.object(api, "judge", self.judge),
            patch.object(api, "save_score", self.save),
        ):
            mock.start()
            self.addCleanup(mock.stop)
        self.client = TestClient(api.app)

    def post(self, url=URL):
        return self.client.post("/read", json={"url": url})

    def test_reads_scores_and_returns_the_story(self):
        response = self.post()
        self.assertEqual((response.status_code, response.json()), (200, STORY))
        self.read.assert_awaited_once_with(URL)
        self.assertTrue(self.judge.await_args.args[0]["read"])  # judged on the full page
        self.save.assert_awaited_once()

    def test_only_web_links(self):
        for url in ("ftp://example.com", "javascript:alert(1)", "https://" + "a" * 2000):
            self.assertEqual(self.post(url).status_code, 400)
        self.assertEqual(self.calls, [])

    def test_needs_interests_first(self):
        self.answers["profile"] = []
        self.assertEqual(self.post().status_code, 409)
        self.read.assert_not_awaited()

    def test_a_scored_story_costs_nothing(self):
        self.answers["scored"] = [{"id": "abc"}]
        self.assertEqual(self.post().json(), STORY)
        self.assertFalse(any("added_days" in query for query in self.calls))
        self.read.assert_not_awaited()
        self.judge.assert_not_awaited()

    def test_daily_limit(self):
        self.answers["slot"] = []
        self.assertEqual(self.post().status_code, 429)
        self.read.assert_not_awaited()

    def test_unreadable_page(self):
        self.read.return_value = None
        response = self.post()
        self.assertEqual(response.status_code, 422)
        self.assertIn("couldn't read", response.json()["detail"])
        self.judge.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
