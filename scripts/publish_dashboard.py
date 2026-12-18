"""Export only dashboard aggregates and restore the two issuance archives."""
import argparse
import json
from pathlib import Path
import shutil

BASE = Path(__file__).resolve().parents[1]
DATA = BASE / "data/hourly"
PUBLIC = {"headlines": "headlines.json", "regions": "regions.json", "issued": "issued.json",
          "latest": "latest.json", "verified": "verified.json",
          "backtest": "backtest.json", "sf": "sf/latest.json"}
ARCHIVES = ("forecasts", "sf/issued")


def transfer(src, dest):
    for folder in ARCHIVES:
        for path in (src / folder).glob("*.json"):
            target = dest / folder / path.name
            target.parent.mkdir(exist_ok=True, parents=True)
            if not target.exists():
                shutil.copyfile(path, target)


def export(output, archive=True):
    output.mkdir(exist_ok=True, parents=True)
    page = (BASE / "backend/hourly.html").read_text()
    page = page.replace("'/api/hourly/'+view", "'./'+view+'.json'")
    (output / "index.html").write_text(page)
    shutil.copyfile(BASE / "backend/world.svg", output / "world.svg")
    (output / ".nojekyll").touch()
    for name, path in PUBLIC.items():
        source = DATA / path
        if source.exists():
            json.loads(source.read_text())
            shutil.copyfile(source, output / (name + ".json"))
    if archive:
        transfer(DATA, output / "history")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--restore", action="store_true")
    parser.add_argument("--no-archive", action="store_true")
    args = parser.parse_args()
    if args.restore:
        transfer(args.output / "history", DATA)
        if (args.output / "regions.json").is_file():
            DATA.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(args.output / "regions.json", DATA / "regions.json")
    else:
        export(args.output, not args.no_archive)
