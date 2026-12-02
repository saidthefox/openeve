"""Settings: an address the public record no longer uses is read as the one it uses now."""
import json

from openeve import config, paths


def _write(cfg):
    paths.ensure()
    with open(paths.CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(cfg, f)


def test_other_addresses_are_left_alone():
    before = config.load()
    try:
        _write({"public_url": "https://open.example.org"})
        assert config.load()["public_url"] == "https://open.example.org"
        _write({"public_url": ""})
        assert config.load()["public_url"] == ""
    finally:
        _write(before)


def test_an_earlier_versions_folder_is_moved_to_the_new_name_once(tmp_path):
    """The program was Fox HUD and kept its files under other names: they move with it, never over anything."""
    from openeve import paths
    old, new = tmp_path / "eve-hud", tmp_path / "nested" / "openeve"
    old.mkdir()
    (old / "config.json").write_text('{"public_url": "https://example.org"}')
    (old / "fox-hud.log").write_text("a line")
    assert paths.moved_in(((str(old), str(new)),)) == [(str(old), str(new))]
    assert not old.exists() and (new / "config.json").read_text().startswith('{"public_url"')
    assert (new / "openeve.log").read_text() == "a line" and not (new / "fox-hud.log").exists()
    assert paths.moved_in(((str(old), str(new)),)) == []                # nothing left to move
    old.mkdir()
    (old / "config.json").write_text("{}")
    assert paths.moved_in(((str(old), str(new)),)) == []                # the new one is there: left alone
    assert (old / "config.json").exists() and "example.org" in (new / "config.json").read_text()
