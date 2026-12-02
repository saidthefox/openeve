-- What two programs agree on, one program alone does not undo. A report that would overturn a
-- twice-confirmed owner, or remove a twice-confirmed signature, is kept here as a vote until a
-- second, different program says the same.
--   kind 'office' / 'structure': value = the owner or type claimed;  kind 'gone': value = ''
CREATE TABLE votes(
  kind TEXT NOT NULL, system_id INTEGER NOT NULL, subject TEXT NOT NULL, value TEXT NOT NULL,
  reporter TEXT NOT NULL, at TEXT NOT NULL,
  PRIMARY KEY(kind, system_id, subject, value, reporter)) WITHOUT ROWID;
