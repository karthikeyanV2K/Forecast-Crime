import csv
import gzip
import hashlib
import json
from pathlib import Path
import unittest

from backend.india_history import CATEGORIES, MOTIVES, STATES, SUM_HEADS, numbers, parse_geography, parse_motives

ROOT = Path(__file__).resolve().parents[1] / "data/india/2012"

class IndiaHistoryTest(unittest.TestCase):
    def test_source_archive(self):
        m=json.loads((ROOT/"manifest.json").read_text())
        seen=set()
        counts={}
        rows=0
        state_totals={}
        motive_totals={}
        for item in m["archive"]:
            path=ROOT/item["file"]
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),item["sha256"])
            with gzip.open(path,"rt",encoding="utf-8") as f:
                header,*entries=list(csv.reader(f))
            self.assertEqual(len(entries),item["rows"])
            expected = [f"{c}:{v}" for v in MOTIVES for c in ("murder","culpable_homicide")] if item["table"]=="motives" else list(CATEGORIES)
            self.assertEqual(header,["level","state_ut_2012","area_2012",*expected])
            for level,state,area,*raw in entries:
                key=(item["table"],level,state,area)
                self.assertNotIn(key,seen)
                seen.add(key)
                self.assertEqual(len(raw),len(expected))
                v=list(map(int,raw))
                self.assertTrue(all(x>=0 for x in v))
                rows+=len(v)
                counts[(item["table"],level)]=counts.get((item["table"],level),0)+1
                if item["table"]=="motives":
                    self.assertEqual(sum(v[:-2:2]),v[-2])
                    self.assertEqual(sum(v[1:-2:2]),v[-1])
                    motive_totals[state]=v[-2:]
                else:
                    self.assertEqual(sum(v[i] for i in SUM_HEADS),v[-1])
                    if level=="state_ut": state_totals[state]=[v[0],v[2]]
        self.assertEqual(set(state_totals),set(STATES))
        self.assertEqual(state_totals,motive_totals)
        self.assertEqual(counts[("district","police_district")],776)
        self.assertEqual(counts[("city","city")],79)
        self.assertEqual(counts[("district","state_ut")],35)
        self.assertEqual(rows,27710)
        self.assertEqual(rows,m["coverage"]["rows"])

    def test_numeric_missing_not_zero(self):
        self.assertIsNone(numbers("1 SAMPLE 5 NA 7",3))
        self.assertEqual(numbers("1 SAMPLE 5 0 7",3),("1 SAMPLE",(5,0,7)))

    def test_reject_incomplete_panels(self):
        with self.assertRaises(ValueError): parse_geography("one panel","district")
        with self.assertRaises(ValueError): parse_motives("one panel")

    def test_reject_inconsistent_row(self):
        header="(1) (2)\nANDHRA PRADESH\n"
        first=header+"1 SAMPLE 0 0 0 1 0 0 0 0 0 0\n"
        blank=header+"1 SAMPLE "+"0 "*10
        with self.assertRaisesRegex(ValueError,"reconciliation"):
            parse_geography("\f".join([first,blank,blank]),"district")

    def test_reject_panel_identity_mismatch(self):
        header="(1) (2)\nANDHRA PRADESH\n"
        first=header+"1 SAMPLE "+"0 "*10
        second=header+"1 DIFFERENT "+"0 "*10
        with self.assertRaisesRegex(ValueError,"identities"):
            parse_geography("\f".join([first,second,first]),"district")

if __name__=="__main__":
    unittest.main()
