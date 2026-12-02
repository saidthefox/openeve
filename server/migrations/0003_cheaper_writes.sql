-- Every index is one more row written per report, and the free plan allows 100,000 a day.
-- The index on (reporter, received) existed only to count a program's reports in the last hour.
-- A small counter does that for one written row per request instead of one per report.
DROP INDEX reports_reporter;
CREATE TABLE quota(reporter TEXT NOT NULL, hour TEXT NOT NULL, n INTEGER NOT NULL, PRIMARY KEY(reporter, hour)) WITHOUT ROWID;
