-- Upserts a CSV from `ascendingscraping convert` into AscendingMonk's pages
-- table, matching on url. Pages missing from the CSV are never deleted.
--
--   psql -f scripts/import_pages.sql < pages.csv
--
-- Connects with the PG* environment variables (PGHOST, PGDATABASE, PGUSER,
-- ...), as AscendingMonk's importer role. Any error rolls the whole import
-- back.

\set ON_ERROR_STOP on

BEGIN;
SET LOCAL lock_timeout = '10s';

-- copy_order numbers rows in file order, which is oldest first
CREATE TEMP TABLE import_pages (
    LIKE public.pages INCLUDING DEFAULTS,
    copy_order bigint GENERATED ALWAYS AS IDENTITY
) ON COMMIT DROP;

-- pstdin: psql's standard input, not this file
\copy import_pages (title, url, language, last_updated, content) FROM pstdin WITH (FORMAT csv, HEADER match)

-- A URL can be in the CSV more than once (several crawls in one DB).
-- One statement can't upsert a row twice, so keep only the newest:
-- copy_order DESC puts each URL's newest row first, DISTINCT ON keeps it.
CREATE TEMP TABLE newest ON COMMIT DROP AS
SELECT DISTINCT ON (url) title, url, language, last_updated, content
FROM import_pages
ORDER BY url, copy_order DESC;

-- title is the primary key, but pages are matched by url, and two URLs can
-- get one title (one heading on one site). That clash would abort the whole
-- import, so a title goes to one URL: the one holding it in production,
-- else the first by URL. The other rows are skipped and listed below.
-- The lock (held to COMMIT) stops another import from taking a title
-- between this check and the insert; readers aren't blocked.
LOCK TABLE public.pages IN SHARE ROW EXCLUSIVE MODE;
CREATE TEMP TABLE skipped ON COMMIT DROP AS
SELECT title, url
FROM (
    SELECT n.title, n.url,
        coalesce(p.url, min(n.url) OVER (PARTITION BY n.title)) AS owner
    FROM newest n
    LEFT JOIN public.pages p ON p.title = n.title
) candidates
WHERE url <> owner;

INSERT INTO public.pages AS p (title, url, language, last_updated, content)
SELECT title, url, language, last_updated, content
FROM newest n
WHERE NOT EXISTS (SELECT FROM skipped s WHERE s.url = n.url)
ON CONFLICT (url) DO UPDATE SET
    title = EXCLUDED.title,
    language = EXCLUDED.language,
    last_updated = EXCLUDED.last_updated,
    content = EXCLUDED.content
WHERE (p.title, p.language, p.last_updated, p.content)
    IS DISTINCT FROM
    (EXCLUDED.title, EXCLUDED.language, EXCLUDED.last_updated,
     EXCLUDED.content);

SELECT count(*) > 0 AS any_skipped FROM skipped \gset
\if :any_skipped
\echo 'Skipped, their title belongs to another URL:'
SELECT title, url FROM skipped ORDER BY title, url;
\endif

COMMIT;
