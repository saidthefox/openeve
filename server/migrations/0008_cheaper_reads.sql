-- Reads cost rows too (the free plan allows 5,000,000 rows read a day, and on 2026-12-01 about 200
-- visits to the front page used them all).
--   The latest changes (/v1/recent) sorted every fact by date to show 60: an index on the date of
--   the two kinds it shows lets it read just those 60.
CREATE INDEX facts_recent ON facts(since DESC) WHERE kind IN ('office','structure');
--   The offices of one owner (/v1/offices?owner=) are asked for in any spelling of capitals, which
--   the index on (kind, value) cannot answer, so every office was read: an index that ignores case.
CREATE INDEX facts_owner ON facts(value COLLATE NOCASE) WHERE kind='office';
