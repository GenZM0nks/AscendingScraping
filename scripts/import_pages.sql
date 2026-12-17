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
INSERT INTO public.pages AS p (title, url, language, last_updated, content)
SELECT DISTINCT ON (url) title, url, language, last_updated, content
FROM import_pages
ORDER BY url, copy_order DESC
ON CONFLICT (url) DO UPDATE SET
    title = EXCLUDED.title,
    language = EXCLUDED.language,
    last_updated = EXCLUDED.last_updated,
    content = EXCLUDED.content
WHERE (p.title, p.language, p.last_updated, p.content)
    IS DISTINCT FROM
    (EXCLUDED.title, EXCLUDED.language, EXCLUDED.last_updated,
     EXCLUDED.content);

COMMIT;
