# AscendingScraping
is a project for our crawler and scraper for the search engine [here](https://github.com/GenZM0nks/AscendingMonk).
We use `uv` for project management and easy set up of dependencies. Currently, the project depends on `httpx` for a HTTP client, `selectolax` for HTML parsing and `PyStemmer` for stemming words in different languages (uses Snowball). Note that this requires Python 3.15 and its developer tools.

## Crawling
```
uv run ascendingscraping crawl [--config config.yaml] [--db crawl.sqlite3]
```
The crawler starts from each allowlist entry's `seeds` plus the search results for `crawl.seed_queries`.
Queries are grouped by language, and each one is sent only to the entries serving that language.
It then fetches pages one at a time through the polite `Session` and follows links the allowlist permits: matched by `url_allow` and not by `url_deny`.
`url_deny` is enforced for every request (crawler, `Session.get()`, redirect targets), not only by the crawler.
A domain stops when its `max_pages` / `max_failed_pages` budget is used up.
Each run starts fresh. An interrupted run is never resumed; it stays in the database with `runs.finished_at` empty.

Output (SQLite):
- `pages`: one row per stored page. `html` is zlib-compressed UTF-8, and `language` is taken from `<html lang>`, then a URL locale, then the entry's `language`.
Only links inside the element whose id is the entry's `links_within` (e.g. `mw-content-text`) are followed and recorded, so navigation and sidebars don't use up the budget.
- `links`: every out-link of a stored page. `on_allowlist = 0` means the link was recorded but not crawled, and so does `follow = 0` (nofollow).
- `fetches`: what happened to each URL (stored / failed / skipped, with the reason).
