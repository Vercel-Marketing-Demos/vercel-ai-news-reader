"""Signal's private API. It has no public route: the web app and Ask Signal reach it through service
bindings. It reads a link you paste in with the same reader and scoring the scorer daemon uses.
A podcast episode goes to the scorer daemon through the queue, since only its container can transcribe."""

import hashlib

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from vercel.queue import ALL_DEPLOYMENTS, QueueClient

from articles import read_article
from db import connect, fetch_all
from podcasts import TRANSCRIBE_BELOW
from scoring import judge, save_score

# Anyone with Signal's link can paste one in, and each costs an LLM call, so cap them per day.
LINKS_PER_DAY = 20

app = FastAPI()

# Pinned so the scorer daemon always polls the region these messages are sent to.
queue = QueueClient(region="iad1", deployment=ALL_DEPLOYMENTS)


class Link(BaseModel):
    url: str


@app.post("/read")
async def read(link: Link):
    """Tell me about this: read a link, score it against your interests, and add it to your feed."""
    url = link.url.strip()
    if not url.startswith(("https://", "http://")) or len(url) > 2000:
        raise HTTPException(400, "Paste a full link, starting with https://.")
    article_id = hashlib.sha1(url.encode()).hexdigest()[:16]  # the id the scorer gives feed stories

    async with await connect() as conn:
        profile = next(iter(await fetch_all(conn, "select about, topics from profile")), None)
        if not profile:
            raise HTTPException(409, "Tell Signal what you care about first, on Setup.")

        # Already read and scored, from a feed or an earlier paste: add it to your feed, no new cost.
        if await fetch_all(
            conn,
            """update articles set added_at = coalesce(added_at, now())
               where id = %s and exists (select 1 from scores where article_id = %s and score is not null)
               returning id""",
            article_id, article_id,
        ):
            return await story(conn, article_id)

        if not await fetch_all(
            conn,
            """insert into added_days (day, links) values (current_date, 1)
               on conflict (day) do update set links = added_days.links + 1 where added_days.links < %s
               returning links""",
            LINKS_PER_DAY,
        ):
            raise HTTPException(429, f"Signal has read its {LINKS_PER_DAY} links for today. Try again tomorrow.")

        page = await read_article(url)
        if not page:
            raise HTTPException(422, "Signal couldn't read that page. Some sites block readers like it.")

        # A story already in Signal keeps its headline, source, and date; it gets the page's text.
        [article] = await fetch_all(
            conn,
            """insert into articles (id, url, title, source, published_at, text, image, description, author, audio_url, read_at, added_at)
               values (%s, %s, %s, %s, now(), %s, %s, %s, %s, %s, now(), now())
               on conflict (id) do update set text = excluded.text, image = excluded.image,
                 description = excluded.description, author = excluded.author, audio_url = excluded.audio_url,
                 read_at = now(), added_at = coalesce(articles.added_at, now())
               returning id, title, source, text, true as read""",
            article_id, url, page["title"] or url, page["site"], page["text"], page["image"], page["description"],
            page["author"], page["audio_url"],
        )

        # A podcast episode with only show notes: the scorer daemon listens to it, then scores it.
        # Until then the story waits in your feed, unscored.
        if page["audio_url"] and len(page["text"]) < TRANSCRIBE_BELOW:
            await conn.execute("delete from scores where article_id = %s", (article_id,))
            await queue.send("transcribe", {"id": article_id})
            print(f"[api] listening to {article['title']}  (added by you)")
            return await story(conn, article_id)

        result = await judge(article, profile)
        await save_score(conn, article_id, article, result, profile)
        print(f"[api] {result['score']:>3}  {article['title']}  (added by you)")
        return await story(conn, article_id)


async def story(conn, article_id: str) -> dict:
    """What Signal made of a story: enough for the web app to open it, and for Ask Signal to answer."""
    [row] = await fetch_all(
        conn,
        """select a.id, a.title, a.source, a.url, s.score, s.why, s.detail, s.takeaways,
                  a.audio_url is not null and a.transcribed_at is null and s.article_id is null as listening
           from articles a left join scores s on s.article_id = a.id where a.id = %s""",
        article_id,
    )
    return row


@app.post("/rescore")
async def rescore():
    """Your interests changed, so ask the scorer daemon to rescore recent articles."""
    await queue.send("rescore", {})
    print("[api] queued a rescore")
    return {"queued": True}
