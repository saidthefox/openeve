-- Wormhole connections players went through: one row per pair of systems (a < b).
--   code     the hole's type as seen on the side the reporter came from ("K162" is the far side of any hole)
--   from_id  which of the two that side was
-- A hole lives a day or two, so a connection counts as open only for the lifetime of its type from
-- first_at; a new hole between the same two systems later starts the row again.
CREATE TABLE links(
  a INTEGER NOT NULL, b INTEGER NOT NULL, code TEXT NOT NULL DEFAULT '', from_id INTEGER,
  first_at TEXT NOT NULL, seen_at TEXT NOT NULL, agree INTEGER NOT NULL DEFAULT 1, last_reporter TEXT NOT NULL,
  PRIMARY KEY(a, b));
CREATE INDEX links_seen ON links(seen_at);

-- What EVE's own public API says about every system, fetched about once an hour and kept whole:
--   name 'activity' (jumps and kills of the last hour), 'sov', 'fw', 'incursions'
CREATE TABLE feeds(name TEXT PRIMARY KEY, at TEXT NOT NULL, body TEXT NOT NULL);
