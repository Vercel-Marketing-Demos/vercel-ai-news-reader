"""Signal's scorer. Runs continuously as a Vercel Daemon:

- Every 15 minutes it scans the news sources, reads each new article, and scores it.
- When you change your interests, the web app queues a "rescore" and it rescores recent articles.
- When you paste a podcast episode into "Tell me about this", the API queues a "transcribe".
"""

import asyncio
import signal
from functools import lru_cache

import numpy as np
import psycopg
from fastembed import TextEmbedding
from vercel.queue import ALL_DEPLOYMENTS, QueueClient, subscribe

from articles import read_article
from db import connect, fetch_all
from podcasts import TRANSCRIBE_BELOW, transcribe
from scoring import BRIEF_CHARS, ask, is_brief, judge, save_score
from sources import fetch_stories

SCAN_EVERY_SECONDS = 15 * 60
READ_ATTEMPTS = 3  # tries at reading an article's page before keeping its feed summary
READ_BATCH_SIZE = 100
RESCORE_BATCH_SIZE = 100
LLM_CONCURRENCY = 4
llm_slots = asyncio.Semaphore(LLM_CONCURRENCY)
# A cheap local embedding model filters articles before any LLM call. Only articles whose headline
# and opening are at least this similar to one of your interests get scored.
RELEVANCE_THRESHOLD = 0.6
# For headline-only stories (is_brief), other sources' stories this similar are worth asking about;
# an LLM confirms. Similarity alone can't tell the same announcement from the same topic (measured on
# real stories).
COVERAGE_SHORTLIST = 0.7

embedder = TextEmbedding("BAAI/bge-small-en-v1.5")  # downloaded into the image at build time


SAME_NEWS_PROMPT = """Are these two stories about the same specific announcement or event, not just the
same topic or company?
A: {a[title]} ({a[source]}). {a_text}
B: {b[title]} ({b[source]}). {b_text}"""


@lru_cache(maxsize=10_000)
def embed(text: str) -> np.ndarray:
    vector = next(embedder.embed([text]))
    return vector / np.linalg.norm(vector)


def document(article: dict) -> np.ndarray:
    return embed(f"{article['title']}. {article['text'][:500]}")


def is_relevant(article: dict, interests: list[str]) -> bool:
    return max(float(document(article) @ embed(interest)) for interest in interests) >= RELEVANCE_THRESHOLD


async def same_news(a: dict, b: dict) -> bool:
    prompt = SAME_NEWS_PROMPT.format(a=a, b=b, a_text=a["text"][:600], b_text=b["text"][:600])
    schema = {"type": "object", "properties": {"same": {"type": "boolean"}}, "required": ["same"], "additionalProperties": False}
    async with llm_slots:
        return (await ask(prompt, schema, max_tokens=64))["same"]


async def find_coverage(conn: psycopg.AsyncConnection, article: dict) -> dict | None:
    """Another source's readable story about the same news, for a story we only have the headline of."""
    candidates = await fetch_all(
        conn,
        """
        select id, title, source, text from articles
        where source <> %s and length(text) >= %s
          and published_at between %s::timestamptz - interval '3 days' and %s::timestamptz + interval '3 days'
        """,
        article["source"], BRIEF_CHARS, article["published_at"], article["published_at"],
    )
    ranked = sorted(((float(document(article) @ document(c)), c) for c in candidates), key=lambda pair: -pair[0])
    for similarity, candidate in ranked[:3]:
        if similarity < COVERAGE_SHORTLIST:
            break
        if await same_news(article, candidate):
            return candidate
    return None


async def score(conn: psycopg.AsyncConnection, articles: list[dict], profile: dict | None = None) -> None:
    if profile is None:
        profile = next(iter(await fetch_all(conn, "select about, topics from profile")), None)
    if not profile:
        return  # nothing to score against until you say what you care about

    interests = [profile["about"], *profile["topics"]]
    relevant, no_match = [], []
    for article in articles:
        (relevant if is_relevant(article, interests) else no_match).append(article)
    print(f"[scorer] {len(relevant)} of {len(articles)} articles look relevant; asking the LLM to score them")

    # Record the ones that aren't a match too (a null score), so the feed can tell them apart
    # from articles that haven't been checked yet (no row at all).
    async with conn.cursor() as cursor:
        await cursor.executemany(
            """
            insert into scores (article_id, score, why, topics) values (%s, null, null, '{}')
            on conflict (article_id) do update set score = null, why = null, topics = '{}'
            """,
            [(article["id"],) for article in no_match],
        )

    async def score_one(article: dict) -> None:
        try:
            if article.get("audio_url") and not article.get("transcribed_at") and len(article["text"]) < TRANSCRIBE_BELOW:
                article = await listen(conn, article)
            # With only a headline, read another source's coverage of the same news instead, if any.
            coverage = article.get("coverage") or (await find_coverage(conn, article) if is_brief(article) else None)
            subject = article
            if coverage:
                subject = {**article, "source": f"{article['source']}, via {coverage['source']}'s coverage",
                           "text": coverage["text"], "read": True}
            # Shared with scheduled scans, so simultaneous scan/rescore tasks also stay bounded.
            async with llm_slots:
                result = await judge(subject, profile)
            if is_brief(article):  # remember the coverage, or that there's none yet
                await conn.execute(
                    "update articles set covered_by = %s where id = %s", (coverage and coverage["id"], article["id"])
                )
            await save_score(conn, article["id"], subject, result, profile)
            via = f"  (via {coverage['source']})" if coverage else "  (headline only)" if is_brief(article) else ""
            print(f"[scorer] {result['score']:>3}  {article['title']}{via}")
        except Exception as error:  # one bad story must not stop this or later batches
            print(f"[scorer] couldn't score {article['title']}: {error!r}")

    # Bound task creation as well as in-flight requests.
    for offset in range(0, len(relevant), LLM_CONCURRENCY):
        await asyncio.gather(*(score_one(article) for article in relevant[offset:offset + LLM_CONCURRENCY]))


async def listen(conn: psycopg.AsyncConnection, article: dict) -> dict:
    """An episode whose page is only show notes: score what was said in it instead."""
    try:
        text = await transcribe(article["audio_url"])
    except Exception as error:
        print(f"[scorer] couldn't transcribe {article['title']}; scoring its show notes: {error!r}")
        return article
    await conn.execute(
        "update articles set text = %s, transcribed_at = now(), read_at = coalesce(read_at, now()) where id = %s",
        (text, article["id"]),
    )
    return {**article, "text": text, "read": True}


async def scan() -> None:
    async with await connect() as conn:
        stories = await fetch_stories(await fetch_all(conn, "select name, url from feeds where enabled"))
        new = []
        for story in stories:
            # Inserting claims the article, so even with several daemon instances each one is read once.
            new += await fetch_all(
                conn,
                """
                insert into articles (id, url, title, source, published_at, text, audio_url)
                values (%s, %s, %s, %s, %s, %s, %s)
                on conflict do nothing
                returning id, url, title, source, text, published_at, audio_url, false as read
                """,
                story.id, story.url, story.title, story.source, story.published_at, story.text, story.audio_url,
            )

        # Read the page of each new article, and retry recent ones whose page failed before (the
        # site was slow, down, or blocked us), so one bad moment doesn't leave a story judged on its
        # feed summary forever. Claiming a read counts the attempt, so instances never double up.
        claimed = await fetch_all(
            conn,
            """
            update articles set read_attempts = read_attempts + 1
            where id in (
              select id from articles
              where read_at is null and read_attempts < %s
                and (id = any(%s) or published_at > now() - interval '7 days')
              order by read_attempts, published_at desc
              limit %s
              for update skip locked
            )
            returning id, url, title, source, text, published_at, audio_url, transcribed_at, false as read
            """,
            READ_ATTEMPTS, [article["id"] for article in new], READ_BATCH_SIZE,
        )
        pages = await asyncio.gather(*(read_article(article["url"]) for article in claimed))
        read = {}
        for article, page in zip(claimed, pages):
            if not page or not page["text"]:
                print(f"[scorer] couldn't read {article['url']}; keeping the feed's summary for now")
                continue
            await conn.execute(
                """update articles set text = %s, image = %s, description = %s, author = %s, read_at = now(),
                     covered_by = null where id = %s""",
                (page["text"], page["image"], page["description"], page["author"], article["id"]),
            )
            read[article["id"]] = {**article, "text": page["text"], "read": True}

        # Score the new articles, and rescore older ones whose page we could finally read.
        to_score = [read.pop(article["id"], article) for article in new] + list(read.values())
        print(f"[scorer] scanned {len(stories)} stories, {len(new)} new, {len(read)} read again")
        if to_score:
            await score(conn, to_score)
            await cover_headlines(conn, [article for article in to_score if not is_brief(article)])


async def cover_headlines(conn: psycopg.AsyncConnection, readable: list[dict]) -> None:
    """Coverage often comes later: OpenAI announces, then The Verge writes it up. When a new readable story
    matches a recent headline-only one from another source, rescore that one from the coverage."""
    waiting = await fetch_all(
        conn,
        """
        select id, title, source, text, published_at, false as read from articles
        where read_at is null and length(text) < %s and covered_by is null
          and published_at > now() - interval '3 days' and source in (select name from feeds where enabled)
        """,
        BRIEF_CHARS,
    )
    covered = []
    for article in waiting:
        if any(r["source"] != article["source"] and float(document(article) @ document(r)) >= COVERAGE_SHORTLIST
               for r in readable):
            if coverage := await find_coverage(conn, article):
                covered.append({**article, "coverage": coverage})
    if covered:
        print(f"[scorer] found coverage for {len(covered)} headline-only stories")
        await score(conn, covered)


@subscribe(topic="rescore", consumer_group="scorer")
async def on_rescore(message: dict[str, str]) -> None:
    await rescore_pending()


@subscribe(topic="transcribe", consumer_group="scorer")
async def on_transcribe(message: dict[str, str]) -> None:
    """An episode you pasted into "Tell me about this": listen to it, then score it. You asked, so it skips
    the quick relevance check. A redelivered message rescores but doesn't transcribe again."""
    async with await connect() as conn:
        profile = next(iter(await fetch_all(conn, "select about, topics from profile")), None)
        episodes = await fetch_all(
            conn,
            """select id, title, source, text, audio_url, transcribed_at, true as read from articles
               where id = %s and audio_url is not null""",
            message["id"],
        )
        for article in episodes if profile else []:
            if not article["transcribed_at"]:
                article = await listen(conn, article)
            async with llm_slots:
                result = await judge(article, profile)
            await save_score(conn, article["id"], article, result, profile)
            print(f"[scorer] {result['score']:>3}  {article['title']}  (added by you)")


async def rescore_pending() -> None:
    async with await connect() as conn:
        # Treat queue messages only as hints. Claim the current DATABASE profile
        # atomically, regardless of the sender's deployment or message contents.
        # Persist before paid work: retries/restarts must not spend twice for a version.
        claimed = await fetch_all(conn, """
            update rescore_state as state
            set version = profile.version, started_at = now()
            from profile
            where state.id = true and profile.id = true
              and state.version < profile.version
              and (state.started_at is null or state.started_at <= now() - interval '15 minutes')
            returning profile.about, profile.topics
        """)
        if not claimed:
            return
        print("[scorer] admitted a changed profile; rescoring recent articles")
        articles = await fetch_all(
            conn,
            """select a.id, a.title, a.source, a.text, a.published_at, a.read_at is not null as read,
                      a.audio_url, a.transcribed_at,
                      case when c.id is null then null
                           else json_build_object('id', c.id, 'title', c.title, 'source', c.source, 'text', c.text)
                      end as coverage
               from articles a left join articles c on c.id = a.covered_by
               where a.published_at > now() - interval '3 days'
                 and (a.source in (select name from feeds where enabled) or a.added_at is not null)
               order by a.published_at desc, a.id limit %s""",
            RESCORE_BATCH_SIZE,
        )
        await score(conn, articles, claimed[0])


async def scan_until(stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            # Recover missed sends and changes deferred by the durable worker cooldown.
            await rescore_pending()
            await scan()
        except Exception as error:  # a source or the network failed; try again next round
            print(f"[scorer] scan failed: {error!r}")
        try:
            await asyncio.wait_for(stop.wait(), timeout=SCAN_EVERY_SECONDS)
        except TimeoutError:
            pass


async def main() -> None:
    # Same region the api service sends to. ALL_DEPLOYMENTS keeps work flowing across redeploys.
    queue = QueueClient(region="iad1", deployment=ALL_DEPLOYMENTS)
    stop = asyncio.Event()
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, stop.set)

    # One task group: if a queue poller fails, the daemon exits with the error in its logs
    # and Vercel restarts it, instead of the poller dying silently while scans carry on.
    async with asyncio.TaskGroup() as tasks:
        pollers = [tasks.create_task(queue.poll_and_handle(handler)) for handler in (on_rescore, on_transcribe)]
        await scan_until(stop)
        # Work interrupted here was never acknowledged, so the queue redelivers it.
        for poller in pollers:
            poller.cancel()


if __name__ == "__main__":
    asyncio.run(main())
