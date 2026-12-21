from datetime import date
import csv
import io
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import nsw_daily as nsw
import france_monthly as fr


def nsw_rows():
    return [
        ["NSW Recorded Crime Statistics 01JAN2020 to 02JAN2020"],
        [], [], ["Date", *(value[1] for value in nsw.SERIES.values())],
        ["01JAN2020", *([0] * len(nsw.SERIES))],
        ["02JAN2020", *([2] * len(nsw.SERIES))],
    ]


def test_nsw_explicit_zero_and_date_bounds():
    data = nsw.parse_rows(nsw_rows())
    for key in nsw.SERIES:
        assert nsw.select(data, key, date(2020, 1, 1), date(2020, 1, 2)) == {date(2020, 1, 1): 0}


@pytest.mark.parametrize("change", ["missing", "blank", "duplicate"])
def test_nsw_missing_invalid_or_duplicate_rejected(change):
    rows = nsw_rows()
    if change == "missing":
        rows.pop()
    elif change == "blank":
        rows[-1][1] = None
    else:
        rows[-1][0] = rows[-2][0]
    with pytest.raises(ValueError):
        nsw.parse_rows(rows)


def french_csv(duplicate=False):
    out = io.StringIO()
    writer = csv.DictWriter(out, sorted(fr._REQUIRED), delimiter=";")
    writer.writeheader()
    for _, title, detail, unit, _ in fr.SERIES.values():
        row = dict(Valeurs="12", Unite_temps="2025M01", Titre=title,
                   SourceGraphique="SSMSI, fixture", Zone_geographique="France",
                   Champ="France", Periodicite="Mensuelle", Unite_de_compte=unit,
                   Detail_complementaire=detail, Statistique="Nombre",
                   Nomenclature="Non Renseigné", Declinaison="Non Renseigné",
                   Ordonnees={"Infractions":"Nombre d'infractions",
                              "Véhicules":"Nombre de véhicules",
                              "Victimes":"Nombre de victimes"}[unit])
        writer.writerow(row)
        if duplicate:
            writer.writerow(row)
    return out.getvalue().encode()


def test_french_native_month_and_duplicate_rejection():
    data = fr.parse(french_csv())
    assert all(v == {date(2025, 1, 1): 12} for v in data.values())
    with pytest.raises(ValueError):
        fr.parse(french_csv(duplicate=True))
