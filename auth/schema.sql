CREATE TABLE IF NOT EXISTS oauth_state (
  id TEXT PRIMARY KEY, verifier TEXT NOT NULL, expires INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
  id TEXT PRIMARY KEY, payload TEXT NOT NULL, expires INTEGER NOT NULL,
  refresh_lock INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS sessions_expires ON sessions(expires);
CREATE INDEX IF NOT EXISTS oauth_state_expires ON oauth_state(expires);

CREATE TABLE IF NOT EXISTS deepseek_dispatch_guard (
  id INTEGER PRIMARY KEY CHECK(id=1), until_ts INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS feedback_meta (
  key TEXT PRIMARY KEY, value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS feedback_votes (
  arxiv_id TEXT PRIMARY KEY, vote INTEGER NOT NULL, updated_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS feedback_follows (
  author_key TEXT PRIMARY KEY, author_name TEXT NOT NULL, follow INTEGER NOT NULL, updated_at INTEGER NOT NULL
);
