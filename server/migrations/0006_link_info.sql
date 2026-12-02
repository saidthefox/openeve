-- What a wormhole's Show Info window said about a connection, and when:
--   life_h  hours it had left AT MOST at info_at ("less than 1 day" = 24, "less than 4 hours" = 4); 0 = not said
--   mass    'stable' (over half left) | 'reduced' (under half) | 'critical' (under a tenth) | ''
--   size    largest hull: small | medium | large | xlarge | capital | ''
--   dest    where it leads as seen from info_from ("Class 1-3 wormhole systems", "High security space")
ALTER TABLE links ADD COLUMN life_h INTEGER NOT NULL DEFAULT 0;
ALTER TABLE links ADD COLUMN mass TEXT NOT NULL DEFAULT '';
ALTER TABLE links ADD COLUMN size TEXT NOT NULL DEFAULT '';
ALTER TABLE links ADD COLUMN dest TEXT NOT NULL DEFAULT '';
ALTER TABLE links ADD COLUMN info_at TEXT NOT NULL DEFAULT '';
ALTER TABLE links ADD COLUMN info_from INTEGER;
