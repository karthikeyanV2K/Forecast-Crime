import os,sys,tempfile,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
from geography_detail import build,read
from world_coverage import catalog

def row(ident,name,kind,feature,country="MT"):
    return "\t".join(map(str,[ident,name,name,"",35.9,14.4,kind,feature,country,"","01","","","","0","","","Europe/Malta","2026-12-19"]))+"\n"

class DetailTests(unittest.TestCase):
    def test_import_search_paging_and_old_index_retained(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/"MT.zip"
            with zipfile.ZipFile(source,"w") as z:
                z.writestr("MT.txt",row(1,"Small Village","P","PPL")+row(2,"An Island","T","ISL")+row(3,"Other mountain","T","MT")+row(4,"Foreign","P","PPL","FR"))
            self.assertEqual(build("MT",source,root),2)
            self.assertEqual(read("MT","",0,1,root)["total"],2)
            self.assertEqual(read("MT","Island",0,20,root)["rows"][0][5],"island")
            self.assertEqual(read("MT","%",0,20,root)["total"],0)
            self.assertIsNone(read("FR","",0,20,root))
            with patch.dict(os.environ,{"GEONAMES_DETAIL_DIR":str(root)}):
                result=catalog("MT","Island")
                self.assertEqual(result["country_detail_scope"],"geonames_country_extract")
                self.assertEqual(result["cities"][0]["kind"],"island")
                self.assertEqual(result["cities"][0]["coverage_state"],"catalog_only")
            with zipfile.ZipFile(source,"w") as z:z.writestr("MT.txt","corrupt")
            with self.assertRaises(ValueError):build("MT",source,root)
            self.assertEqual(read("MT","",0,20,root)["total"],2)
if __name__=="__main__":unittest.main()
