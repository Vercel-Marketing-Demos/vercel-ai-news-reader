"""How Signal judges one article against your interests, and saves the result. Shared by the scorer
daemon (every story in your feed) and the Python API (a link you paste in)."""

import json
import re

import psycopg
from openai import AsyncOpenAI
from psycopg.types.json import Jsonb
from vercel.oidc.aio import get_vercel_oidc_token

LLM = "anthropic/claude-haiku-5.5"
# An article whose page couldn't be read, with less text than this, is only a headline and a line of
# summary (OpenAI blocks cloud servers; some Hacker News links are paywalled).
BRIEF_CHARS = 1000

PROMPT = """You help a reader decide which tech news is worth their time.
What they care about, in their words: {about}
Topics they follow: {topics}
Headline: {title} ({source})
Article (may be cut short): {text}

Rate from 0 to 100 how much this story matters to them. Then explain why in one line of at most
25 words, speaking to them as "you". If there's more worth saying, add 2 or 3 sentences (at most 60
words) with the rest of why it matters to them; otherwise leave that empty. If they follow topics,
list the ones this story is about.

Then list 2 to 4 key takeaways from the article, each at most 15 words.

Then pick up to 3 key points. For each, copy a short passage from the article word for word (at
most 25 words), and add a note of at most 20 words on what it means for them.
Use only what the article says; don't invent details.

How to write (everything they read: the why, the detail, takeaways, and notes):
- Plain words a busy person understands at a glance. Avoid jargon; if a technical term is needed, say
  what it means in a few words.
- Lead with the point. One idea per sentence. No filler, and don't open with "This matters to you
  because": the page already labels it "Why it matters to you".
- Be concrete: what changed, and what it means for them or what they could do about it.
- Don't repeat the headline, and don't restate their interests ("You follow X, and this..."): start
  with what the story changes for them.
- Stay within the word and sentence limits above; shorter is better."""

BRIEF_PROMPT = """You help a reader decide which tech news is worth their time.
What they care about, in their words: {about}
Topics they follow: {topics}
Headline: {title} ({source})
Publisher's summary (the article itself couldn't be read): {text}

Rate from 0 to 100 how much this story likely matters to them. Then explain why in one line of at most
25 words, speaking to them as "you". If they follow topics, list the ones this story is about.
Go only by the headline and summary; don't guess at details they don't give.

How to write:
- Plain words a busy person understands at a glance. Avoid jargon; if a technical term is needed, say
  what it means in a few words.
- Lead with the point. One idea per sentence. No filler, and don't open with "This matters to you
  because": the page already labels it "Why it matters to you".
- Be concrete: what changed, and what it means for them or what they could do about it.
- Don't repeat the headline, and don't restate their interests ("You follow X, and this..."): start
  with what the story changes for them.
- Stay within the word and sentence limits above; shorter is better."""


def answer_schema(topics: list[str], brief: bool = False) -> dict:
    if brief:  # only a headline to go on: a score and one line, no invented depth
        properties = {"score": {"type": "integer"}, "why": {"type": "string"}}
        if topics:
            properties["topics"] = {"type": "array", "items": {"type": "string", "enum": topics}}
        return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}
    properties = {
        "score": {"type": "integer"},
        "why": {"type": "string"},
        "detail": {"type": "string"},
        "takeaways": {"type": "array", "items": {"type": "string"}},
        "points": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"quote": {"type": "string"}, "note": {"type": "string"}},
                "required": ["quote", "note"],
                "additionalProperties": False,
            },
        },
    }
    if topics:  # tags for the feed's filter, chosen only from the reader's own topics
        properties["topics"] = {"type": "array", "items": {"type": "string", "enum": topics}}
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def is_brief(article: dict) -> bool:
    return not article.get("read", True) and len(article["text"]) < BRIEF_CHARS


async def ask(prompt: str, schema: dict, max_tokens: int = 1536) -> dict:
    # Per call: the daemon's token is refreshed every few minutes, and the API's comes with each request.
    client = AsyncOpenAI(api_key=await get_vercel_oidc_token(), base_url="https://ai-gateway.vercel.sh/v1", max_retries=0, timeout=30)
    response = await client.chat.completions.create(
        model=LLM,
        max_tokens=max_tokens,  # room for the whole answer; you pay only for what the model writes
        messages=[{"role": "user", "content": prompt}],
        response_format={"type": "json_schema", "json_schema": {"name": "answer", "schema": schema}},
        # No extended thinking: Haiku 5.5 otherwise decides per article whether to think, and its
        # thinking counts toward max_tokens. On real articles that cut off half the answers, and
        # doubled the time and output cost, with no better scores.
        extra_body={"reasoning": {"effort": "none"}},
    )
    choice = response.choices[0]
    if choice.finish_reason == "length":
        raise ValueError("the answer was cut off at max_tokens")
    return json.loads(choice.message.content)


async def judge(article: dict, profile: dict) -> dict:
    fields = {"about": profile["about"], "topics": ", ".join(profile["topics"]) or "none", **article}
    if is_brief(article):
        return await ask(BRIEF_PROMPT.format(**fields), answer_schema(profile["topics"], brief=True))
    return await ask(PROMPT.format(**fields), answer_schema(profile["topics"]))


# Compare passages loosely: ignore spacing, case, and curly vs straight quotes.
STRAIGHT_QUOTES = str.maketrans("‘’“”", "''\"\"")


def squash(text: str) -> str:
    return " ".join(text.translate(STRAIGHT_QUOTES).split()).lower()


def find(passage: str, paragraph: str) -> re.Match | None:
    # The same loose match, as a span of the original paragraph (the translation keeps its length).
    words = (re.escape(word) for word in passage.translate(STRAIGHT_QUOTES).split())
    return re.search(r"\s+".join(words), paragraph.translate(STRAIGHT_QUOTES), re.IGNORECASE)


# The web app slices strings in UTF-16 code units, where an emoji counts as two.
def js_index(text: str, index: int) -> int:
    return len(text[:index].encode("utf-16-le")) // 2


# What the open story shows of the article: the first two paragraphs, plus each paragraph that holds
# a key passage, marked, with Signal's note. "gap" means paragraphs were skipped before this one;
# the rest of the article stays at the source.
def reading(text: str, points: list[dict]) -> list[dict]:
    paragraphs = [paragraph.strip() for paragraph in text.split("\n") if paragraph.strip()]
    if not paragraphs:
        return []
    shown = {0: None, 1: None} if len(paragraphs) > 1 else {0: None}
    for point in points:
        for index, paragraph in enumerate(paragraphs):
            if (match := find(point["quote"], paragraph)) and not shown.get(index):
                shown[index] = {"mark": [js_index(paragraph, match.start()), js_index(paragraph, match.end())], "note": point["note"]}
                break
    view, previous = [], -1
    for index in sorted(shown):
        view.append({"text": paragraphs[index], "gap": index > previous + 1, **(shown[index] or {})})
        previous = index
    return view


async def save_score(conn: psycopg.AsyncConnection, article_id: str, subject: dict, result: dict, profile: dict) -> None:
    """Save the LLM's answer for an article. `subject` is what it read: the article, or coverage of it."""
    topics = [topic for topic in result.get("topics", []) if topic in profile["topics"]]
    # Show a passage as a quote only if the article really says it.
    points = [p for p in result.get("points", [])[:3] if squash(p["quote"]) in squash(subject["text"])]
    await conn.execute(
        """
        insert into scores (article_id, score, why, detail, topics, points, takeaways, reading)
        values (%s, %s, %s, %s, %s, %s, %s, %s)
        on conflict (article_id) do update
          set score = excluded.score, why = excluded.why, detail = excluded.detail, topics = excluded.topics,
              points = excluded.points, takeaways = excluded.takeaways, reading = excluded.reading
        """,
        (
            article_id, result["score"], result["why"], result.get("detail", "").strip() or None, topics,
            Jsonb(points), result.get("takeaways", [])[:4], Jsonb([] if is_brief(subject) else reading(subject["text"], points)),
        ),
    )
