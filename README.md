# AscendingScraping
is a project for our crawler and scraper for the search engine [here](https://github.com/GenZM0nks/AscendingMonk).
We use `uv` for project management and easy set up of dependencies. Currently, the project depends on `httpx` for a HTTP client, `selectolax` for HTML parsing and `PyStemmer` for stemming words in different languages (uses Snowball). Note that this requires Python 3.15 and its developer tools.

## Crawling
```
uv run ascendingscraping crawl [--config config.yaml] [--db crawl.sqlite3] [--resume]
```
The crawler starts from each allowlist entry's `seeds` plus the search results for `crawl.seed_queries`.
Queries are grouped by language, and each one is sent only to the entries serving that language.
It then fetches pages one at a time through the polite `Session` and follows links the allowlist permits: matched by `url_allow` and not by `url_deny`.
`url_deny` is enforced for every page request (crawler, `Session.get()`, redirect targets), not only by the crawler. Search API calls are the one exception: an entry's own API endpoint is only reachable through `Domain.call_api()`, only for searches, and never as a page.
A domain stops when its `max_pages` / `max_failed_pages` budget is used up.
An interrupted run stays in the database with `runs.finished_at` empty.

Each run starts fresh, unless given `--resume`. Then it reads every earlier run in the database, interrupted ones included:
- URLs earlier runs got a page from (`visited`) are not fetched again.
- A page is skipped as a duplicate only if the canonical URL it declares has itself been fetched and stored (its final URL is that canonical). A canonical a page only claims proves nothing, so that page is still fetched and stored on its own.
- New seeds are queued first, then the links earlier runs found but never fetched, so the crawl picks up where it stopped. Failed URLs, and URLs skipped before a request, are tried again.
- `max_pages` still counts per run, so each run gets a fresh budget for new pages.

Output (SQLite):
- `pages`: one row per stored page. `html` is zlib-compressed UTF-8, and `language` is taken from `<html lang>`, then a URL locale, then the entry's `language`.
Only links inside the element whose id is the entry's `links_within` (e.g. `mw-content-text`) are followed and recorded, so navigation and sidebars don't use up the budget. If that entry is missing, we fall back to pulling all links (including nav links and header links).
- `links`: every out-link of a stored or noindex page. `on_allowlist = 0` means the link was recorded but not crawled, and so does `follow = 0` (nofollow).
- `visited`: every URL we got a page from, as requested and after redirects, stored or not (noindex, duplicate, not HTML).
- `fetches`: what happened to each URL (stored / failed / skipped, with the reason).

## Importing into AscendingMonk
```
scripts/import_to_production.sh --db crawl.sqlite3
```
Production's database is only reachable on its Docker network, so this script does it all from your machine: it converts the named crawl (or takes a finished CSV instead of `--db`), copies the CSV over `scp`, and runs the import in a one-off container on that network. It needs SSH access to the Docker host and `IMPORT_SSH_HOST` set; see the script's header.

To import into a database you can reach directly, run the two steps yourself:
```
uv run ascendingscraping convert --db crawl.sqlite3 pages.csv
psql -f scripts/import_pages.sql < pages.csv
```
`psql` connects with the `PG*` environment variables (`PGHOST`, `PGDATABASE`, `PGUSER`, `PGPASSWORD`, `PGSSLMODE`), as AscendingMonk's importer role, which may only create temporary tables and read, add and update `pages`. Pages are upserted by `url` in one transaction, so any error rolls back the whole import, and pages missing from the CSV are never deleted. A page whose title (AscendingMonk's primary key) belongs to another URL in production, or to another URL in the CSV that sorts first, is skipped and listed instead.
