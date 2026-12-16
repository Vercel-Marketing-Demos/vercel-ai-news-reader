"""Turns a podcast episode into text, so Signal scores what was said, not just the show notes."""

import asyncio
import base64
import re
import tempfile
from pathlib import Path

import httpx
from vercel.oidc.aio import get_vercel_oidc_token

from articles import ARTICLE_CHARS, download

MODEL = "openai/gpt-4o-mini-transcribe"
EPISODE_BYTES = 400_000_000
MINUTES = 45  # about as much talk as an article's ARTICLE_CHARS holds
PART_SECONDS = 600  # each part is one request, and the parts are sent at once
# Feeds whose episode pages are this short have only show notes, so the audio is worth reading.
TRANSCRIBE_BELOW = 8_000


async def transcribe(audio_url: str) -> str:
    with tempfile.TemporaryDirectory() as folder:
        episode = Path(folder) / "episode"
        await download(audio_url, episode, EPISODE_BYTES)
        # Cut the start of the episode into small mono parts; speech needs no more than that.
        # Only local files may be opened, so a playlist posing as an episode can't make ffmpeg fetch URLs.
        ffmpeg = await asyncio.create_subprocess_exec(
            "ffmpeg", "-nostdin", "-loglevel", "error", "-protocol_whitelist", "file", "-i", str(episode),
            "-t", str(MINUTES * 60), "-vn", "-ac", "1", "-ar", "16000", "-b:a", "32k",
            "-f", "segment", "-segment_time", str(PART_SECONDS), f"{folder}/part%03d.mp3",
        )
        if await ffmpeg.wait():
            raise RuntimeError("ffmpeg couldn't read the episode")
        parts = [part.read_bytes() for part in sorted(Path(folder).glob("part*.mp3"))]

    async with httpx.AsyncClient(timeout=300) as client:
        texts = await asyncio.gather(*(transcribe_part(client, part) for part in parts))
    return paragraphs(" ".join(texts))[:ARTICLE_CHARS]


async def transcribe_part(client: httpx.AsyncClient, audio: bytes) -> str:
    response = await client.post(
        "https://ai-gateway.vercel.sh/v4/ai/transcription-model",
        headers={
            "authorization": f"Bearer {await get_vercel_oidc_token()}",
            "ai-gateway-protocol-version": "0.0.1",
            "ai-transcription-model-specification-version": "4",
            "ai-model-id": MODEL,
        },
        json={"audio": base64.b64encode(audio).decode(), "mediaType": "audio/mpeg"},
    )
    response.raise_for_status()
    return response.json()["text"]


def paragraphs(text: str, sentences: int = 5) -> str:
    # Transcripts come back as one block; the open story shows text a paragraph at a time.
    split = re.split(r"(?<=[.!?])\s+", text.strip())
    return "\n".join(" ".join(split[i:i + sentences]) for i in range(0, len(split), sentences))
