# mediawiki-mcp

A lightweight, polite `stdio` MCP server for querying any MediaWiki instance via `api.php` with:

- Automatic **rate limiting** (`<= 1` request/sec by default) and configurable `User-Agent`
- Table-preserving **HTML-to-Markdown** conversion
- Local **SQLite + FTS5 cache** (`cache/wiki_cache.db`) for instant repeat lookups and offline full-text search

## Usage

Run directly with `uv`:

```bash
MEDIAWIKI_API_URL="https://example.org/w/api.php" \
MEDIAWIKI_USER_AGENT="mediawiki-mcp/0.1 (contact@example.org)" \
  uv run python server.py
```

Or register with an MCP client such as Claude Code:

```bash
claude mcp add -s user mediawiki \
  -e MEDIAWIKI_API_URL="https://example.org/w/api.php" \
  -e MEDIAWIKI_USER_AGENT="mediawiki-mcp/0.1 (contact@example.org)" \
  -- uv --directory /path/to/mediawiki-mcp run python server.py
```

## Tools

- `search_wiki(query, limit=10)` — Combines title prefix search and full-text search via `api.php`.
- `get_wiki_page(title, offset=0, max_chars=20000, force_refresh=False)` — Fetches a page as clean Markdown and caches it locally.
- `get_wiki_section(title, section, force_refresh=False)` — Extracts a specific Markdown section (and its subsections).
- `search_cached_wiki(query, limit=10)` — Searches locally cached pages offline via SQLite FTS5 (`bm25` ranked).
- `list_category_pages(category, limit=50)` — Lists pages in a MediaWiki category.

## Environment Variables

| Variable | Default | Description |
| :--- | :--- | :--- |
| `MEDIAWIKI_API_URL` | `https://en.wikipedia.org/w/api.php` | Target MediaWiki `api.php` endpoint |
| `MEDIAWIKI_USER_AGENT` | `mediawiki-mcp/0.1 (https://git.sartin.in/mediawiki-mcp/)` | Custom `User-Agent` sent to `api.php` |
| `MEDIAWIKI_MIN_INTERVAL_SEC` | `1.05` | Minimum seconds between upstream API requests |
| `MEDIAWIKI_CACHE_TTL_HOURS` | `168` (7 days) | Hours before cached pages refresh (`0` = never expire) |
| `MEDIAWIKI_CACHE_DIR` | `./cache` | Directory for `wiki_cache.db` |
