import importlib.util
from pathlib import Path

module = Path(__file__).resolve().parents[1] / "scripts/publish_dashboard.py"
spec = importlib.util.spec_from_file_location("publish_dashboard", module)
publisher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publisher)


def test_export_and_restore(tmp_path, monkeypatch):
    data, output = tmp_path / "data", tmp_path / "public"
    monkeypatch.setattr(publisher, "DATA", data)
    (data / "forecasts").mkdir(parents=True)
    (data / "sf/issued").mkdir(parents=True)
    for filename in ["forecasts/a.json", "sf/issued/b.json", "latest.json", "sf/latest.json"]:
        (data / filename).write_text("{}")
    (data / "private.csv").write_text("raw")
    publisher.export(output)
    assert not (output / "private.csv").exists()
    assert (output / "sf.json").read_text() == "{}"
    assert "/api/hourly/" not in (output / "index.html").read_text()
    restored = tmp_path / "restored"
    publisher.transfer(output / "history", restored)
    assert (restored / "forecasts/a.json").exists()
    assert (restored / "sf/issued/b.json").exists()
    (restored / "forecasts/a.json").write_text("first")
    publisher.transfer(output / "history", restored)
    assert (restored / "forecasts/a.json").read_text() == "first"
