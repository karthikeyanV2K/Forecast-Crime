import sys, tempfile, types, unittest
from pathlib import Path
from datetime import datetime, timezone
from unittest.mock import patch
import json
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
import d1_storage as d

class Client:
    def __init__(self):self.data={};self.published=[]
    def snapshot(self,view):return self.data.get(view)
    def publish(self,archive,views):
        self.published.append(views)
        self.data.update(views)

class RegionalStorageTests(unittest.TestCase):
    def test_geometry_tuple_json_readback(self):
        self.assertTrue(d.same({"boundary":[[1,2],[3,4]]},{"boundary":((1,2),(3,4))}))
        self.assertFalse(d.same({"boundary":[[1,2],[3,4]]},{"boundary":((3,4),(1,2))}))
    def test_regional_job_dispatch_and_weekly_dedup(self):
        import colombia_regions as c
        import international_sources as e
        view="regional-colombia-injury"
        value={"fetched_at":datetime.now(timezone.utc).isoformat(),"target_year":datetime.now(timezone.utc).year+1,"locations":{"a":{"state":"historical_only"}}}
        client=Client()
        hourly=types.SimpleNamespace(save=lambda path,data:path.write_text(json.dumps(data)))
        with tempfile.TemporaryDirectory() as root, patch.dict(sys.modules,{"hourly":hourly}),patch.object(c,"refresh",return_value=value) as refresh:
            d.refresh_atlas(client,view,Path(root))
            self.assertEqual(client.data[view],value)
            self.assertIn(view,client.data["national-index"]["checks"])
            d.refresh_atlas(client,view,Path(root))
            self.assertEqual(refresh.call_count,1)
            self.assertEqual(len(client.published),2)
        self.assertEqual(set(d.REGIONAL_VIEWS),set(e.REGIONAL_VIEWS)|set(c.VIEWS))
if __name__=="__main__":unittest.main()
