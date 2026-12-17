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

CREATE TEMP TABLE import_pages (LIKE public.pages INCLUDING DEFAULTS)
    ON COMMIT DROP;

-- pstdin: psql's standard input, not this file
\copy import_pages (title, url, language, last_updated, content) FROM pstdin WITH (FORMAT csv, HEADER match)

INSERT INTO public.pages AS p (title, url, language, last_updated, content)
SELECT title, url, language, last_updated, content FROM import_pages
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
