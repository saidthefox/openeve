-- Capital ships seen on grid: one row per sighting. A hull seen again in the same system within a
-- quarter of an hour is the same sighting (its last_at moves on); later than that it is a new one.
-- The site shows the sightings of the last quarter of an hour; the daily file carries them all.
-- No pilot or ship name is ever part of it: the hull, how many at most, and when.
CREATE TABLE capitals(
  id INTEGER PRIMARY KEY, system_id INTEGER NOT NULL, hull TEXT NOT NULL, most INTEGER NOT NULL, now INTEGER NOT NULL,
  first_at TEXT NOT NULL, last_at TEXT NOT NULL, agree INTEGER NOT NULL DEFAULT 1, last_reporter TEXT NOT NULL);
CREATE INDEX capitals_last ON capitals(last_at);
CREATE INDEX capitals_system ON capitals(system_id, hull, last_at);
