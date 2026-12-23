import csv,gzip,hashlib,json,tempfile,unittest,zipfile
from pathlib import Path
from backend.global_history_archive import chicago,longest,world_bank
from backend.postal_reference import build,lookup

DATA=Path(__file__).resolve().parents[1]/"data/global-history"

class ArchiveTest(unittest.TestCase):
    def test_verified_archive(self):
        manifest=json.loads((DATA/"manifest.json").read_text())
        self.assertEqual(manifest["unavailable"],{})
        union=set();annual=0;counts=0;hours=0
        for name,s in manifest["sources"].items():
            observed=0;seen=set()
            for f in s["files"]:
                path=DATA/f["file"]
                self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),f["sha256"])
                with gzip.open(path,"rt") as z:
                    header,*rows=list(csv.reader(z))
                self.assertEqual(len(rows),f["rows"])
                if name=="chicago-hourly":
                    year=f["file"][8:12];n=sum(int(x) for r in rows for x in r[1:] if x)
                    self.assertEqual(n,s["years"][year]["reported_rows"]);counts+=n
                    nonempty=sum(bool(x) for r in rows for x in r[1:]);hours+=nonempty
                    self.assertEqual(nonempty,s["years"][year]["observed_hour_bins"])
                else:
                    start=header.index("1990")
                    for row in rows:
                        self.assertNotIn(tuple(row[:start]),seen);seen.add(tuple(row[:start]))
                        union.add(row[0]);observed+=sum(bool(x) for x in row[start:])
            if name!="chicago-hourly":self.assertEqual(observed,s["observations"]);annual+=observed
        self.assertEqual((len(union),annual,counts,hours),(214,33986,8481463,219139))

    def test_no_zero_filling_and_totals(self):
        rows=[{"day":"2001-01-01T00:00:00.000","hour":"3","n":"5"}]
        self.assertEqual(chicago(rows,2001,5),{("2001-01-01",3):5})
        with self.assertRaises(ValueError):chicago(rows,2001,6)
        with self.assertRaises(ValueError):chicago(rows*2,2001,10)

    def test_gap(self):
        self.assertEqual(longest([1990,1991,1993,1994,1995]),3)

    def test_postal_reference_not_crime(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)
            with zipfile.ZipFile(p/"a.zip","w") as z:
                z.writestr("allCountries.txt","IN\t625001\tSample\tState\t01\tDistrict\t02\t\t\t9.9\t78.1\t4\n")
            m=build(p/"a.zip",p/"a.sqlite");self.assertEqual(m["rows"],1)
            r=lookup(p/"a.sqlite","IN","625001")
            self.assertFalse(r["incident_location"]);self.assertEqual(len(r["rows"]),1)
            self.assertEqual(lookup(p/"a.sqlite","IN","999999")["rows"],[])

if __name__=="__main__":unittest.main()
