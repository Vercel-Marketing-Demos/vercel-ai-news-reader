"""Read untrusted article links without granting access to the daemon's or the API's network."""

import asyncio
import html
import io
import ipaddress
import re
import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import trafilatura
from pypdf import PdfReader

ARTICLE_CHARS = 40_000  # the whole story for nearly every article; caps the rare giant page, and its cost
PAGE_BYTES = 25_000_000  # a web page or PDF bigger than this isn't an article
PDF_PAGES = 30  # a paper's argument is in its first pages, and ARTICLE_CHARS cuts the rest anyway
USER_AGENT = "Mozilla/5.0 (compatible; Signal/1.0)"
MAX_REDIRECTS = 10
# Translation/tunneling can turn an apparently public IPv6 address into a private IPv4
# destination. Do not support these mechanisms for article fetching.
IPV6_TRANSITION_NETWORKS = tuple(
    map(
        ipaddress.ip_network,
        (
            "64:ff9b::/96",
            "64:ff9b:1::/48",
            "2002::/16",
            "2001::/32",
        ),
    )
)


def is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if not ip.is_global or ip.is_multicast or ip.is_unspecified or ip.is_reserved:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        if (
            ip.scope_id
            or ip.ipv4_mapped
            or any(ip in network for network in IPV6_TRANSITION_NETWORKS)
        ):
            return False
    return True


async def pinned_url(url: httpx.URL) -> httpx.URL:
    if url.scheme not in ("http", "https") or not url.host or url.userinfo:
        raise ValueError("article URL must be HTTP(S), with a host and no credentials")
    # Bound resolution as well as the HTTP request. Reject mixed public/private DNS
    # answers, empty results, and non-public literals (including unusual IPv4 syntax).
    addresses = await asyncio.wait_for(
        asyncio.get_running_loop().getaddrinfo(
            url.host,
            url.port or (443 if url.scheme == "https" else 80),
            type=socket.SOCK_STREAM,
        ),
        timeout=10,
    )
    if not addresses or not all(is_public(address[4][0]) for address in addresses):
        raise ValueError("article destination is not public")
    # Connect only to this validated numeric address, never re-resolve the hostname.
    return url.copy_with(host=addresses[0][4][0])


@asynccontextmanager
async def open_url(url: str) -> AsyncIterator[httpx.Response]:
    """The response at the end of url's redirects, unread, so callers can cap how much they take."""
    original = httpx.URL(url)
    async with httpx.AsyncClient(
        timeout=10,
        follow_redirects=False,
        trust_env=False,
        # Different hostnames may share an IP. Never reuse a connection with another
        # hostname's TLS session; also do not route untrusted reads via env proxies.
        limits=httpx.Limits(max_keepalive_connections=0),
    ) as client:
        for hop in range(MAX_REDIRECTS + 1):
            pinned = await pinned_url(original)
            # Construct requests explicitly: a cookie jar keyed by the pinned IP
            # must not forward cookies between unrelated sites sharing that IP.
            request = httpx.Request(
                "GET",
                pinned,
                headers={
                    "host": original.netloc.decode("ascii"),
                    "user-agent": USER_AGENT,
                },
                # HTTPcore uses this name for both SNI and certificate validation;
                # TLS verification stays enabled while TCP connects to the pinned IP.
                extensions={"sni_hostname": original.raw_host.decode("ascii")},
            )
            response = await client.send(request, stream=True)
            try:
                if (
                    response.status_code in (301, 302, 303, 307, 308)
                    and "location" in response.headers
                ):
                    if hop == MAX_REDIRECTS:
                        raise ValueError("too many article redirects")
                    # Resolve relative redirects against the real URL, not the pinned IP.
                    original = original.join(response.headers["location"])
                    continue
                response.raise_for_status()
                yield response
                return
            finally:
                await response.aclose()
    raise ValueError("too many article redirects")


async def chunks(response: httpx.Response, limit: int) -> AsyncIterator[bytes]:
    size = 0
    async for chunk in response.aiter_bytes():
        size += len(chunk)
        if size > limit:
            raise ValueError(f"response is over {limit:,} bytes")
        yield chunk


async def fetch_article(url: str) -> httpx.Response:
    async with open_url(url) as response:
        # A podcast episode linked directly is far bigger than a page; the worker downloads it.
        audio = response.headers.get("content-type", "").startswith("audio/")
        body = b"" if audio else b"".join([chunk async for chunk in chunks(response, PAGE_BYTES)])
        return httpx.Response(response.status_code, headers=response.headers, content=body, request=response.request)


async def download(url: str, path: Path, limit: int) -> None:
    """Save a large file, such as a podcast episode, through the same checks as an article."""
    async with open_url(url) as response:
        with path.open("wb") as file:
            async for chunk in chunks(response, limit):
                file.write(chunk)


def read_pdf(data: bytes) -> tuple[str | None, str]:
    """A PDF's title, if it names one, and its text."""
    pdf = PdfReader(io.BytesIO(data))
    text = "\n".join(page.extract_text() or "" for page in pdf.pages[:PDF_PAGES])
    # PDFs break lines at the page's edge. Keep a break only where a sentence ends, so the text
    # reads in paragraphs and quotes can be found in it.
    return pdf.metadata and pdf.metadata.title, re.sub(r"(?<![.!?:])\n", " ", text).strip()


async def read_article(url: str) -> dict | None:
    """Return extracted content only after every destination has passed validation."""
    try:
        response = await fetch_article(url)
    except (httpx.HTTPError, httpx.InvalidURL, OSError, ValueError, TimeoutError) as error:
        # e.g. a 403 from a site that blocks cloud servers, a timeout, or an address we refuse
        print(f"[reader] couldn't fetch {url}: {error!r}")
        return None
    site = httpx.URL(url).host.removeprefix("www.")
    if response.headers.get("content-type", "").startswith("audio/"):
        return {"title": httpx.URL(url).path.rsplit("/", 1)[-1], "site": site, "text": "", "image": None,
                "description": None, "author": None, "audio_url": url}
    if "pdf" in response.headers.get("content-type", "") or response.content.startswith(b"%PDF"):
        try:
            title, text = read_pdf(response.content)
        except Exception as error:  # pypdf raises many kinds of errors on broken files
            print(f"[reader] couldn't read the PDF at {url}: {error!r}")
            return None
        if not text:  # a scan, with images of pages and no text
            print(f"[reader] no text in the PDF at {url}")
            return None
        return {"title": title or httpx.URL(url).path.rsplit("/", 1)[-1], "site": site, "text": text[:ARTICLE_CHARS],
                "image": None, "description": None, "author": None, "audio_url": None}
    page = trafilatura.bare_extraction(response.text, with_metadata=True)
    audio_url = find_audio(response.text, url)
    if audio_url and not (page and page.text):  # an episode page with no show notes
        return {"title": page and page.title or url, "site": site, "text": "", "image": None,
                "description": None, "author": None, "audio_url": audio_url}
    if not page or not page.text:
        print(f"[reader] no article text found at {url} ({response.headers.get('content-type')})")
        return None
    return {
        "title": page.title,
        "site": page.sitename or site,  # names a pasted link, which has no feed
        "text": page.text[:ARTICLE_CHARS],
        "image": page.image if (page.image or "").startswith("https://") else None,
        "description": page.description,
        "author": page.author,
        "audio_url": audio_url,
    }


# A podcast episode's page plays its audio: in an <audio> player (Substack, beehiiv, most hosts),
# or, on Apple Podcasts, from the first streamUrl in the page's data.
AUDIO = re.compile(r'<audio\b[^>]*\bsrc="([^"]+)"|"streamUrl":"([^"]+)"')


def find_audio(page: str, url: str) -> str | None:
    if match := AUDIO.search(page):
        return str(httpx.URL(url).join(html.unescape(match[1] or match[2])))
    return None
