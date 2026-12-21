![mediawiki-mcp — polite, locally-cached MCP server](https://raw.githubusercontent.com/konstantinsartinin/mediawiki-mcp/main/docs/hero.svg)

A tiny, polite `stdio` MCP server (one 375-line Python file) for querying any MediaWiki instance through `api.php`—without hammering volunteer-run wikis or pulling the same 40 KB article ten times in one chat.

- **Polite by default:** `asyncio.Lock` rate limiter enforces `>= 1.05 s` between upstream requests with a real configurable `User-Agent`.
- **Caches its homework:** stores converted Markdown in a local **SQLite + FTS5** database (`cache/wiki_cache.db`) with a 7-day TTL and `bm25()` offline full-text search.
- **Reads like documentation, not soup:** cleans up HTML with BeautifulSoup and converts to Markdown with tables intact.

## How it works

![mediawiki-mcp request, rate-limit, and SQLite FTS5 cache flow](https://raw.githubusercontent.com/konstantinsartinin/mediawiki-mcp/main/docs/flow.svg)

First lookup hits `api.php` politely (one request at a time, spaced apart), strips the cruft, keeps the tables, and saves it locally. Every repeat lookup—or offline FTS5 search—never touches the network.

## Tools

![Five MCP tools exposed by mediawiki-mcp](https://raw.githubusercontent.com/konstantinsartinin/mediawiki-mcp/main/docs/tools.svg)

| Tool | Network | What it does |
|---|---|---|
| `search_wiki(query, limit=10)` | Online | Combines title prefix search and full-text search via `api.php`. |
| `get_wiki_page(title, offset=0, max_chars=20000, force_refresh=False)` | Cached | Fetches a page as clean paginated Markdown and saves it to SQLite. |
| `get_wiki_section(title, section, force_refresh=False)` | Cached | Extracts one Markdown section (and its subsections). |
| `search_cached_wiki(query, limit=10)` | Offline | Instant full-text search across cached pages using SQLite FTS5 (`bm25`). |
| `list_category_pages(category, limit=50)` | Online | Lists pages in a MediaWiki category. |

## Quickstart

Requires **Python 3.11+**. Run directly with `uv`:

```bash
MEDIAWIKI_API_URL="https://example.org/w/api.php" \
MEDIAWIKI_USER_AGENT="mediawiki-mcp/0.1 (contact@example.org)" \
  uv run python server.py
```

Or wire it into an MCP client like Claude Code:

```bash
claude mcp add -s user mediawiki \
  -e MEDIAWIKI_API_URL="https://example.org/w/api.php" \
  -e MEDIAWIKI_USER_AGENT="mediawiki-mcp/0.1 (contact@example.org)" \
  -- uv --directory /path/to/mediawiki-mcp run python server.py
```

## Environment Variables

| Variable | Default | Description |
| :--- | :--- | :--- |
| `MEDIAWIKI_API_URL` | `https://en.wikipedia.org/w/api.php` | Target MediaWiki `api.php` endpoint |
| `MEDIAWIKI_USER_AGENT` | `mediawiki-mcp/0.1 (https://git.sartin.in/mediawiki-mcp/)` | Custom `User-Agent` sent to `api.php` |
| `MEDIAWIKI_MIN_INTERVAL_SEC` | `1.05` | Minimum seconds between upstream API requests |
| `MEDIAWIKI_CACHE_TTL_HOURS` | `168` *(7 days)* | Hours before cached pages refresh (`0` = never expire) |
| `MEDIAWIKI_CACHE_DIR` | `./cache` | Directory for `wiki_cache.db` |

---

*By [Kostya Sartinin](https://sartin.in) · [All projects](https://sartin.in/projects/) · Canonical mirror on [git.sartin.in](https://git.sartin.in/mediawiki-mcp/about/)*
