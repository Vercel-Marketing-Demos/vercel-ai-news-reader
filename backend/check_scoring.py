"""Offline regression: python backend/check_scoring.py.

Uses the real scorer with fake LLM/database calls. No embedding model download,
credentials, or external services are required; install backend/requirements.txt and fastembed.
"""

import asyncio
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

# The embedding model is unrelated to score preparation; do not download it.
with patch("fastembed.TextEmbedding"):
    import scoring
    import worker


PROFILE = {"about": "AI news", "topics": ["AI"]}


def answer():
    return {
        "score": 80,
        "why": "Relevant news",
        "detail": "",
        "topics": ["AI", "unknown"],
        "points": [{"quote": "Useful news", "note": "Worth reading"}],
        "takeaways": ["A useful update"],
    }


def articles():
    # More than one batch: a failure must not prevent the last article's score.
    return [
        {"id": str(index), "title": f"Story {index}", "source": "Hacker News", "text": text}
        for index, text in enumerate(["", " \n\t\n", "Useful news", "Useful news", "Useful news"])
    ]


class ReadingChecks(unittest.TestCase):
    def test_empty_and_blank_articles(self):
        for text in ("", " \n\t\n"):
            with self.subTest(text=text):
                self.assertEqual(scoring.reading(text, []), [])
                self.assertEqual(scoring.reading(text, answer()["points"]), [])

    def test_openings_gaps_and_utf16_marks(self):
        self.assertEqual(scoring.reading(" Only paragraph ", []), [{"text": "Only paragraph", "gap": False}])
        self.assertEqual(scoring.reading("First\n\nSecond", []), [
            {"text": "First", "gap": False}, {"text": "Second", "gap": False},
        ])
        self.assertEqual(scoring.reading("First\nSecond\nSkipped\n😀 Useful   news", answer()["points"]), [
            {"text": "First", "gap": False},
            {"text": "Second", "gap": False},
            {"text": "😀 Useful   news", "gap": True, "mark": [3, 16], "note": "Worth reading"},
        ])


class ScoringChecks(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.conn = MagicMock()
        self.conn.execute = AsyncMock()
        self.conn.cursor.return_value.__aenter__.return_value = AsyncMock()
        self.judge = AsyncMock(side_effect=lambda *_: answer())
        self.patches = [
            patch.object(worker, "llm_slots", asyncio.Semaphore(worker.LLM_CONCURRENCY)),
            patch.object(worker, "is_relevant", return_value=True),
            patch.object(worker, "judge", self.judge),
        ]
        for mock in self.patches:
            mock.start()
            self.addCleanup(mock.stop)

    async def test_empty_articles_and_later_batches_are_saved(self):
        await worker.score(self.conn, articles(), PROFILE)
        self.assertEqual(self.judge.await_count, 5)
        rows = {call.args[1][0]: call.args[1] for call in self.conn.execute.await_args_list}
        self.assertEqual(set(rows), {"0", "1", "2", "3", "4"})
        for article_id in ("0", "1"):
            self.assertEqual(rows[article_id][7].obj, [])
        self.assertIsNone(rows["2"][3])  # an empty detail is stored as no detail
        self.assertEqual(rows["2"][4], ["AI"])
        self.assertEqual(rows["2"][7].obj[0]["text"], "Useful news")

    async def assert_isolated(self):
        await worker.score(self.conn, articles(), PROFILE)
        self.assertEqual(self.judge.await_count, 5)
        saved = {call.args[1][0] for call in self.conn.execute.await_args_list}
        self.assertEqual(saved, {"1", "2", "3", "4"})

    async def test_malformed_answer_is_isolated(self):
        def judge(article, profile):
            return {**answer(), "points": None} if article["id"] == "0" else answer()

        self.judge.side_effect = judge
        await self.assert_isolated()

    async def test_reading_failure_is_isolated(self):
        reading = scoring.reading

        def build(text, points):
            if text == "":
                raise ValueError("bad reading")
            return reading(text, points)

        with patch.object(scoring, "reading", side_effect=build):
            await self.assert_isolated()

    async def test_judge_failure_is_isolated(self):
        def judge(article, profile):
            if article["id"] == "0":
                raise ValueError("bad answer")
            return answer()

        self.judge.side_effect = judge
        await self.assert_isolated()

    async def test_cancellation_propagates(self):
        self.judge.side_effect = asyncio.CancelledError()
        with self.assertRaises(asyncio.CancelledError):
            await worker.score(self.conn, articles()[:1], PROFILE)
        self.conn.execute.assert_not_awaited()

    async def test_episodes_with_only_show_notes_are_transcribed(self):
        episode = {"title": "Episode", "source": "Latent Space", "audio_url": "https://cdn.example/e.mp3"}
        episodes = [
            {**episode, "id": "notes", "text": "Show notes"},
            {**episode, "id": "done", "text": "Show notes", "transcribed_at": "yesterday"},
            {**episode, "id": "long", "text": "Useful news " * 1000},
            {**episode, "id": "fails", "text": "Show notes", "audio_url": "https://cdn.example/broken.mp3"},
        ]

        async def transcribe(url):
            if "broken" in url:
                raise RuntimeError("ffmpeg couldn't read the episode")
            return "Useful news from the episode"

        with patch.object(worker, "transcribe", AsyncMock(side_effect=transcribe)) as listened:
            await worker.score(self.conn, episodes, PROFILE)
        self.assertEqual([call.args[0] for call in listened.await_args_list], [episode["audio_url"], "https://cdn.example/broken.mp3"])
        judged = {call.args[0]["id"]: call.args[0]["text"] for call in self.judge.await_args_list}
        self.assertEqual(judged["notes"], "Useful news from the episode")
        self.assertEqual(judged["fails"], "Show notes")  # scored from its show notes instead
        self.assertEqual(judged["done"], "Show notes")

    async def test_a_pasted_episode_is_transcribed_once_then_scored(self):
        episode = {"id": "e", "title": "Episode", "source": "latent.space", "text": "", "read": True,
                   "audio_url": "https://cdn.example/e.mp3", "transcribed_at": None}

        async def fetch_all(conn, query, *params):
            return [PROFILE] if "from profile" in query else [dict(episode)]

        connection = MagicMock(__aenter__=AsyncMock(return_value=self.conn), __aexit__=AsyncMock(return_value=False))
        with (patch.object(worker, "connect", AsyncMock(return_value=connection)),
              patch.object(worker, "fetch_all", fetch_all),
              patch.object(worker, "is_relevant", return_value=False),  # you asked, so no quick check
              patch.object(worker, "transcribe", AsyncMock(return_value="Useful news")) as listened):
            await worker.on_transcribe({"id": "e"})
            episode["transcribed_at"] = "now"  # the queue redelivers the message
            await worker.on_transcribe({"id": "e"})
        listened.assert_awaited_once()
        self.assertEqual(self.judge.await_count, 2)
        self.assertEqual(self.judge.await_args_list[0].args[0]["text"], "Useful news")



class ScanChecks(unittest.IsolatedAsyncioTestCase):
    """A page that fails to read is retried on later scans, and rescored once it reads."""

    async def scan(self, new, claimed, pages):
        conn = MagicMock()
        conn.execute = AsyncMock()
        queries = iter([[{"name": "Feed", "url": "https://example.com/feed"}], *([row] for row in new), claimed])
        connect = AsyncMock(return_value=MagicMock(
            __aenter__=AsyncMock(return_value=conn), __aexit__=AsyncMock(return_value=False)))
        story = MagicMock(id="x", url="u", title="t", source="s", published_at=None, text="feed summary")
        score = AsyncMock()
        with (
            patch.object(worker, "connect", connect),
            patch.object(worker, "fetch_all", AsyncMock(side_effect=lambda *_: next(queries))),
            patch.object(worker, "fetch_stories", AsyncMock(return_value=[story] * len(new))),
            patch.object(worker, "read_article", AsyncMock(side_effect=lambda url: pages.get(url))),
            patch.object(worker, "score", score),
            patch.object(worker, "cover_headlines", AsyncMock()),
        ):
            await worker.scan()
        updates = [call.args[1] for call in conn.execute.await_args_list]
        scored = score.await_args.args[1] if score.await_args else []
        return updates, scored

    async def test_new_and_retried_pages(self):
        page = {"text": "the full article", "image": None, "description": "d", "author": None}
        new = [{"id": "new", "url": "new-url", "title": "New", "source": "s", "text": "feed summary"}]
        claimed = new + [
            {"id": "retry", "url": "retry-url", "title": "Retried", "source": "s", "text": "old summary"},
            {"id": "still-down", "url": "down-url", "title": "Down", "source": "s", "text": "summary"},
        ]
        updates, scored = await self.scan(new, claimed, {"new-url": page, "retry-url": page})
        self.assertEqual([update[-1] for update in updates], ["new", "retry"])  # read_at set only when read
        self.assertEqual([article["id"] for article in scored], ["new", "retry"])  # still-down keeps waiting
        self.assertTrue(all(article["text"] == "the full article" for article in scored))

    async def test_new_article_whose_page_fails_is_still_scored(self):
        new = [{"id": "new", "url": "new-url", "title": "New", "source": "s", "text": "feed summary"}]
        updates, scored = await self.scan(new, new, {})
        self.assertEqual(updates, [])
        self.assertEqual([(article["id"], article["text"]) for article in scored], [("new", "feed summary")])



class CoverageChecks(unittest.IsolatedAsyncioTestCase):
    """A story we only have the headline of is interpreted from another source's coverage of it."""

    async def asyncSetUp(self):
        self.conn = MagicMock()
        self.conn.execute = AsyncMock()
        self.conn.cursor.return_value.__aenter__.return_value = AsyncMock()
        self.judged = []

        async def judge(article, profile):
            self.judged.append(article)
            return {**answer(), "points": [{"quote": "the new model finds bugs", "note": "n"}]} if article["read"] else \
                {"score": 50, "why": "Headline only", "topics": []}

        for mock in (
            patch.object(worker, "llm_slots", asyncio.Semaphore(worker.LLM_CONCURRENCY)),
            patch.object(worker, "is_relevant", return_value=True),
            patch.object(worker, "judge", judge),
        ):
            mock.start()
            self.addCleanup(mock.stop)
        self.headline = {"id": "h", "title": "Introducing a model", "source": "OpenAI", "text": "One line.",
                         "published_at": "2026-11-08", "read": False}
        self.coverage = {"id": "c", "title": "OpenAI launched a model", "source": "The Verge",
                         "text": "Intro. Reporters say the new model finds bugs fast. " * 30}

    def saved(self):
        insert = next(c for c in self.conn.execute.await_args_list if "insert into scores" in c.args[0])
        link = next(c for c in self.conn.execute.await_args_list if "covered_by" in c.args[0])
        return insert.args[1], link.args[1]

    async def test_headline_uses_coverage(self):
        with patch.object(worker, "find_coverage", AsyncMock(return_value=self.coverage)):
            await worker.score(self.conn, [self.headline], PROFILE)
        self.assertEqual(self.judged[0]["text"], self.coverage["text"])  # judged from the coverage
        self.assertIn("via The Verge", self.judged[0]["source"])
        row, link = self.saved()
        self.assertEqual(link, ("c", "h"))
        self.assertEqual(len(row[5].obj), 1)  # the quote is checked against the coverage it came from
        self.assertTrue(row[7].obj)  # and the reading view shows the coverage

    async def test_headline_without_coverage_stays_brief(self):
        with patch.object(worker, "find_coverage", AsyncMock(return_value=None)):
            await worker.score(self.conn, [self.headline], PROFILE)
        row, link = self.saved()
        self.assertEqual(link, (None, "h"))
        self.assertEqual((row[3], row[5].obj, row[6], row[7].obj), (None, [], [], []))  # no invented depth

    async def test_find_coverage_asks_only_about_similar_stories(self):
        unrelated = {"id": "u", "title": "Weather", "source": "The Verge", "text": "Rain. " * 300}
        vectors = {"h": [1.0, 0.0], "c": [0.8, 0.6], "u": [0.0, 1.0]}
        same = AsyncMock(return_value=True)
        with (
            patch.object(worker, "fetch_all", AsyncMock(return_value=[unrelated, self.coverage])),
            patch.object(worker, "document", lambda a: worker.np.array(vectors[a["id"]])),
            patch.object(worker, "same_news", same),
        ):
            found = await worker.find_coverage(self.conn, self.headline)
        self.assertEqual(found["id"], "c")
        self.assertEqual([c.args[1]["id"] for c in same.await_args_list], ["c"])  # never asked about "u"


if __name__ == "__main__":
    unittest.main()
