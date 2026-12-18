"""Polite, locally-cached stdio MCP server for any MediaWiki instance."""

from __future__ import annotations

import asyncio
import os
import pathlib
import re
import sqlite3
import time
from typing import Any

import httpx
from bs4 import BeautifulSoup
from markdownify import markdownify as to_markdown
from mcp.server.mcpserver import MCPServer

API_URL = os.environ.get("MEDIAWIKI_API_URL", "https://en.wikipedia.org/w/api.php")
MIN_REQUEST_INTERVAL_SEC = float(os.environ.get("MEDIAWIKI_MIN_INTERVAL_SEC", "1.05"))
DEFAULT_CACHE_TTL_SEC = float(os.environ.get("MEDIAWIKI_CACHE_TTL_HOURS", "168")) * 3600
USER_AGENT = os.environ.get(
    "MEDIAWIKI_USER_AGENT",
    "mediawiki-mcp/0.1 (https://git.sartin.in/mediawiki-mcp/)",
)
CACHE_DIR = pathlib.Path(
    os.environ.get("MEDIAWIKI_CACHE_DIR", pathlib.Path(__file__).resolve().parent / "cache")
)
DB_PATH = CACHE_DIR / "wiki_cache.db"

mcp = MCPServer(
    name="mediawiki-mcp",
    instructions=(
        "Use search_wiki to find MediaWiki page titles, then get_wiki_page or "
        "get_wiki_section to read clean Markdown content. Cached pages can also be searched "
        "instantly offline with search_cached_wiki."
    ),
)

_rate_lock = asyncio.Lock()
_last_request_ts = 0.0


def _get_db() -> sqlite3.Connection:
    """Open and initialize the local SQLite cache + FTS5 index."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS pages (
            title TEXT PRIMARY KEY,
            resolved_title TEXT NOT NULL,
            markdown TEXT NOT NULL,
            updated_at REAL NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE VIRTUAL TABLE IF NOT EXISTS pages_fts USING fts5(
            title,
            markdown,
            tokenize='unicode61'
        )
        """
    )
    return conn


def _save_cached_page(title: str, resolved_title: str, markdown: str) -> None:
    """Upsert a rendered Markdown page into SQLite and its FTS5 index."""
    now = time.time()
    with _get_db() as conn:
        conn.execute(
            """
            INSERT INTO pages (title, resolved_title, markdown, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(title) DO UPDATE SET
                resolved_title = excluded.resolved_title,
                markdown = excluded.markdown,
                updated_at = excluded.updated_at
            """,
            (title, resolved_title, markdown, now),
        )
        conn.execute("DELETE FROM pages_fts WHERE title = ?", (resolved_title,))
        conn.execute(
            "INSERT INTO pages_fts (title, markdown) VALUES (?, ?)",
            (resolved_title, markdown),
        )


def _load_cached_page(title: str, force_refresh: bool) -> tuple[str, str] | None:
    """Return (resolved_title, markdown) from cache if fresh, else None."""
    if force_refresh or not DB_PATH.exists():
        return None
    with _get_db() as conn:
        row = conn.execute(
            """
            SELECT resolved_title, markdown, updated_at
            FROM pages
            WHERE lower(title) = lower(?) OR lower(resolved_title) = lower(?)
            LIMIT 1
            """,
            (title, title),
        ).fetchone()
    if not row:
        return None
    if DEFAULT_CACHE_TTL_SEC > 0 and (time.time() - row["updated_at"]) > DEFAULT_CACHE_TTL_SEC:
        return None
    return row["resolved_title"], row["markdown"]


async def _api_get(params: dict[str, Any]) -> dict[str, Any]:
    """Perform a rate-limited MediaWiki API GET request (<= 1 req/sec by default)."""
    global _last_request_ts
    query_params = {**params, "format": "json"}
    headers = {"User-Agent": USER_AGENT}

    async with _rate_lock:
        elapsed = time.monotonic() - _last_request_ts
        if elapsed < MIN_REQUEST_INTERVAL_SEC:
            await asyncio.sleep(MIN_REQUEST_INTERVAL_SEC - elapsed)
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            resp = await client.get(API_URL, params=query_params, headers=headers)
            _last_request_ts = time.monotonic()
            resp.raise_for_status()
            return resp.json()


def _html_to_markdown(html: str) -> str:
    """Convert MediaWiki rendered HTML to compact, table-preserving Markdown."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.select(".toc, .mw-editsection, script, style, noscript"):
        tag.decompose()
    markdown = to_markdown(str(soup), heading_style="ATX")
    markdown = re.sub(r"\n{3,}", "\n\n", markdown)
    return markdown.strip()


def _extract_headings(markdown: str) -> list[str]:
    """Collect Markdown ATX headings for quick navigation."""
    return [line.strip() for line in markdown.splitlines() if re.match(r"^#{1,6}\s+\S", line)]


def _extract_section(markdown: str, section_query: str) -> str | None:
    """Extract the first section matching section_query along with its subsections."""
    lines = markdown.splitlines()
    query_lower = section_query.strip().lower()
    start_idx: int | None = None
    start_level = 0

    for idx, line in enumerate(lines):
        match = re.match(r"^(#{1,6})\s+(.+?)\s*$", line)
        if not match:
            continue
        level = len(match.group(1))
        heading_text = match.group(2).strip().lower()
        if start_idx is None:
            if query_lower == heading_text or query_lower in heading_text:
                start_idx = idx
                start_level = level
        elif level <= start_level:
            return "\n".join(lines[start_idx:idx]).strip()

    if start_idx is not None:
        return "\n".join(lines[start_idx:]).strip()
    return None


async def _fetch_or_cache_page(title: str, force_refresh: bool = False) -> tuple[str, str]:
    """Load a wiki page from cache or fetch and convert it via api.php."""
    cached = _load_cached_page(title, force_refresh=force_refresh)
    if cached is not None:
        return cached

    data = await _api_get(
        {
            "action": "parse",
            "page": title,
            "prop": "text|displaytitle",
            "redirects": 1,
        }
    )
    if "error" in data:
        raise ValueError(data["error"].get("info", f"Failed to fetch page '{title}'"))

    parse_obj = data["parse"]
    resolved_title = parse_obj.get("title", title)
    html = parse_obj["text"]["*"]
    markdown = _html_to_markdown(html)
    _save_cached_page(title, resolved_title, markdown)
    if resolved_title != title:
        _save_cached_page(resolved_title, resolved_title, markdown)
    return resolved_title, markdown


@mcp.tool()
async def search_wiki(query: str, limit: int = 10) -> str:
    """Search the configured MediaWiki instance for pages matching a query.

    Args:
        query: Search terms to look up.
        limit: Maximum number of results to return (1-25).
    """
    clamped_limit = max(1, min(limit, 25))
    data = await _api_get(
        {
            "action": "query",
            "list": "prefixsearch|search",
            "pssearch": query,
            "pslimit": min(5, clamped_limit),
            "srsearch": query,
            "srlimit": clamped_limit,
        }
    )
    query_obj = data.get("query", {})
    prefix_hits = query_obj.get("prefixsearch", [])
    search_hits = query_obj.get("search", [])

    if not prefix_hits and not search_hits:
        return f"No results found for: {query}"

    lines = [f"Search results for '{query}':", ""]
    seen: set[str] = set()

    for item in prefix_hits:
        title = item["title"]
        seen.add(title)
        lines.append(f"- **{title}** (title match)")

    for item in search_hits:
        title = item["title"]
        if title in seen:
            continue
        seen.add(title)
        snippet = BeautifulSoup(item.get("snippet", ""), "html.parser").get_text(" ", strip=True)
        lines.append(f"- **{title}**: {snippet}")

    return "\n".join(lines)


@mcp.tool()
def search_cached_wiki(query: str, limit: int = 10) -> str:
    """Search locally cached wiki pages offline using SQLite FTS5.

    Args:
        query: FTS5 search terms.
        limit: Maximum number of matching pages to return (1-25).
    """
    if not DB_PATH.exists():
        return "Local wiki cache is empty. Use search_wiki and get_wiki_page first."

    clamped_limit = max(1, min(limit, 25))
    sanitized = " ".join(re.findall(r"[\w'-]+", query))
    if not sanitized:
        return "Provide at least one alphanumeric search term."

    with _get_db() as conn:
        rows = conn.execute(
            """
            SELECT title, snippet(pages_fts, 1, '[', ']', '...', 24) AS snip
            FROM pages_fts
            WHERE pages_fts MATCH ?
            ORDER BY bm25(pages_fts)
            LIMIT ?
            """,
            (sanitized, clamped_limit),
        ).fetchall()

    if not rows:
        return f"No cached pages matched '{query}'."

    lines = [f"Cached results for '{query}':", ""]
    for row in rows:
        lines.append(f"- **{row['title']}**: {row['snip']}")
    return "\n".join(lines)


@mcp.tool()
async def get_wiki_page(
    title: str,
    offset: int = 0,
    max_chars: int = 20000,
    force_refresh: bool = False,
) -> str:
    """Fetch a MediaWiki page as clean Markdown (cached locally).

    Args:
        title: Exact or redirect page title from search_wiki.
        offset: Character offset for reading long pages in chunks.
        max_chars: Maximum characters to return per call (default 20000).
        force_refresh: Bypass local cache and fetch fresh content from the wiki.
    """
    try:
        resolved_title, markdown = await _fetch_or_cache_page(title, force_refresh=force_refresh)
    except ValueError as exc:
        return f"Error: {exc}"

    total_len = len(markdown)
    safe_offset = max(0, offset)
    safe_limit = max(500, min(max_chars, 50000))
    chunk = markdown[safe_offset : safe_offset + safe_limit]

    header_lines = [f"# {resolved_title}"]
    if safe_offset == 0:
        headings = _extract_headings(markdown)
        if headings:
            preview = ", ".join(headings[:20])
            suffix = " ..." if len(headings) > 20 else ""
            header_lines.append(f"_Sections: {preview}{suffix}_")

    if safe_offset + len(chunk) < total_len:
        next_offset = safe_offset + len(chunk)
        header_lines.append(
            f"_Showing chars {safe_offset}-{next_offset} of {total_len}. "
            f"Call get_wiki_page(title={resolved_title!r}, offset={next_offset}) or use get_wiki_section._"
        )

    return "\n\n".join(header_lines) + "\n\n" + chunk


@mcp.tool()
async def get_wiki_section(title: str, section: str, force_refresh: bool = False) -> str:
    """Fetch only a specific section (and its subsections) from a MediaWiki page.

    Args:
        title: Wiki page title.
        section: Heading text or substring to match (case-insensitive).
        force_refresh: Bypass local cache and fetch fresh content from the wiki.
    """
    try:
        resolved_title, markdown = await _fetch_or_cache_page(title, force_refresh=force_refresh)
    except ValueError as exc:
        return f"Error: {exc}"

    extracted = _extract_section(markdown, section)
    if extracted is None:
        headings = "\n".join(f"- {h}" for h in _extract_headings(markdown)[:30])
        return (
            f"Section '{section}' not found on '{resolved_title}'. "
            f"Available headings:\n{headings or '(none)'}"
        )
    return f"# {resolved_title}\n\n{extracted}"


@mcp.tool()
async def list_category_pages(category: str, limit: int = 50) -> str:
    """List pages belonging to a MediaWiki category.

    Args:
        category: Category name with or without 'Category:' prefix.
        limit: Maximum number of pages to list (1-100).
    """
    cat_title = category if category.startswith("Category:") else f"Category:{category}"
    clamped_limit = max(1, min(limit, 100))
    data = await _api_get(
        {
            "action": "query",
            "list": "categorymembers",
            "cmtitle": cat_title,
            "cmlimit": clamped_limit,
        }
    )
    members = data.get("query", {}).get("categorymembers", [])
    if not members:
        return f"No pages found in {cat_title}."

    lines = [f"Pages in {cat_title}:", ""]
    for member in members:
        lines.append(f"- {member['title']}")
    return "\n".join(lines)


if __name__ == "__main__":
    mcp.run(transport="stdio")
