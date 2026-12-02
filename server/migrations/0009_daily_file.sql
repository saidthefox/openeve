-- The daily file handed out under /data/latest.json (customs offices and structures on record), kept in
-- pieces because one database value may not exceed 2 MB. Written once a day, read whole.
CREATE TABLE dump(part INTEGER PRIMARY KEY, at TEXT NOT NULL, body TEXT NOT NULL);
