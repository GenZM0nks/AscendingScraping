CREATE TABLE IF NOT EXISTS runs (
    id          INTEGER PRIMARY KEY,
    started_at  TEXT NOT NULL,
    finished_at TEXT
);
CREATE TABLE IF NOT EXISTS pages (
    id           INTEGER PRIMARY KEY,
    run_id       INTEGER NOT NULL REFERENCES runs(id),
    url          TEXT NOT NULL,   -- as requested
    final_url    TEXT NOT NULL,   -- after redirects
    canonical    TEXT NOT NULL,   -- canonical if usable, else final_url
    domain       TEXT NOT NULL,   -- allowlist entry name
    status       INTEGER NOT NULL,
    content_type TEXT,
    language     TEXT,
    fetched_at   TEXT NOT NULL,
    html         BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS links (
    run_id       INTEGER NOT NULL REFERENCES runs(id),
    source       TEXT NOT NULL,    -- final URL of the linking page
                                   -- (stored, or noindex), not its claimed
                                   -- canonical
    destination  TEXT NOT NULL,
    anchor_text  TEXT NOT NULL,
    on_allowlist INTEGER NOT NULL, -- For monitoring whether to update allowlist
    follow       INTEGER NOT NULL  -- 0 if nofollow
);
CREATE TABLE IF NOT EXISTS visited (  -- every URL we got a page from
    run_id    INTEGER NOT NULL REFERENCES runs(id),
    url       TEXT NOT NULL,     -- as requested
    final_url TEXT NOT NULL,     -- after redirects
    canonical TEXT,              -- the canonical the page declared, if HTML
    at        TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS fetches (
    run_id  INTEGER NOT NULL REFERENCES runs(id),
    url     TEXT NOT NULL,
    outcome TEXT NOT NULL,        -- stored, failed, skipped, ...
    detail  TEXT,
    at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS pages_run ON pages(run_id);
CREATE INDEX IF NOT EXISTS links_run ON links(run_id);
