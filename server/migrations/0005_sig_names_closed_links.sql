-- A scanned-down signature's site name; and the moment a wormhole connection was seen to be gone
-- (its signature no longer on the probe scanner), which ends it whatever its type's lifetime says.
ALTER TABLE facts ADD COLUMN extra TEXT NOT NULL DEFAULT '';
ALTER TABLE links ADD COLUMN closed_at TEXT NOT NULL DEFAULT '';
