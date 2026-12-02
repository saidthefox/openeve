-- Every report as it came in. The record the current picture is worked out from, and the way a
-- wrong report gets corrected: a later report of the same thing replaces it.
CREATE TABLE reports(
  id INTEGER PRIMARY KEY, received TEXT NOT NULL, seen_at TEXT NOT NULL, reporter TEXT NOT NULL,
  kind TEXT NOT NULL, system_id INTEGER NOT NULL, subject TEXT NOT NULL, value TEXT NOT NULL);
CREATE INDEX reports_subject ON reports(kind, system_id, subject, id);
CREATE INDEX reports_reporter ON reports(reporter, received);

-- The current picture: one row per thing. value = what the newest report says; agree = how many
-- different reporters have said exactly that since it last changed.
--   kind 'office'    subject = planet ("Keba VI")        value = owner corporation
--   kind 'structure' subject = structure name            value = type ("Astrahus"), may be empty
--   kind 'pilots'    subject = ''                        value = how many pilots were in Local
CREATE TABLE facts(
  kind TEXT NOT NULL, system_id INTEGER NOT NULL, subject TEXT NOT NULL, value TEXT NOT NULL,
  since TEXT NOT NULL, seen_at TEXT NOT NULL, agree INTEGER NOT NULL DEFAULT 1, last_reporter TEXT NOT NULL,
  PRIMARY KEY(kind, system_id, subject));
CREATE INDEX facts_system ON facts(system_id);
CREATE INDEX facts_value ON facts(kind, value);

-- Corporation names EVE has confirmed (or denied), so garbled text never becomes an owner.
CREATE TABLE corps(name TEXT PRIMARY KEY COLLATE NOCASE, exact TEXT, corp_id INTEGER, checked TEXT NOT NULL);
