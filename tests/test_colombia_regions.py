import sys,unittest
from pathlib import Path
from datetime import datetime,timezone
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
import colombia_regions as c
VIEW="regional-colombia-homicide"
NOW=datetime(2026,12,20,tzinfo=timezone.utc)
def row(y,months=12,level="municipality"):
    return {"level":level,"code":"05001" if level=="municipality" else "05","name":"Medellin" if level=="municipality" else "Antioquia","year":str(y),"n":"20","months":str(months)}
def fetch(view,year):
    rows=[row(y) for y in range(2003,year)]+[row(y,level="department") for y in range(2003,year)]
    return 1000,rows
class ColombiaTests(unittest.TestCase):
    def test_region_levels_and_issuance(self):
        data=c.refresh(VIEW,now=NOW,fetch=fetch)
        self.assertEqual(set(data["locations"]),{"department:05","municipality:05001"})
        value=data["locations"]["municipality:05001"]
        self.assertEqual(value["forecast"]["target"],"2027")
        self.assertIsNone(value["forecast"]["observed"])
        self.assertIs(c.refresh(VIEW,prior=data,now=NOW,fetch=fetch),data)
    def test_partial_year_no_zero_fill(self):
        value=c.normalize([row(2020),row(2021,11)],2026)["municipality:05001"]
        self.assertEqual(value["counts"],{2020:20})
        self.assertEqual(value["unknown"],[2021])
    def test_duplicate_fails(self):
        with self.assertRaises(ValueError):c.normalize([row(2020),row(2020)],2026)
    def test_prospective_scoring(self):
        first=c.refresh(VIEW,now=NOW,fetch=fetch)
        later=c.refresh(VIEW,prior=first,now=NOW.replace(year=2028),fetch=fetch)
        issued=later["locations"]["municipality:05001"]["issued"][0]
        self.assertEqual(issued["expected"],first["locations"]["municipality:05001"]["forecast"]["expected"])
        self.assertEqual(issued["observed"],20)
if __name__=="__main__":unittest.main()
