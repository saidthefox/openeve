-- The probe-scanner signature id of a wormhole connection, as seen in each of its two systems.
ALTER TABLE links ADD COLUMN sig_a TEXT NOT NULL DEFAULT '';
ALTER TABLE links ADD COLUMN sig_b TEXT NOT NULL DEFAULT '';
