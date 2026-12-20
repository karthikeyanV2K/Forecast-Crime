"""Mock-only schedule regression; no network or production writes."""
import unittest
from unittest.mock import patch, MagicMock
from backend import d1_storage as d

class RefreshRotation(unittest.TestCase):
    def test_every_view_has_a_daily_slot(self):
        self.assertEqual(set(d.scheduled_atlas_view(s) for s in range(24)),set(d.ATLAS_VIEWS))
        self.assertEqual(len(d.ATLAS_VIEWS),len(set(d.ATLAS_VIEWS)))

    def test_one_atlas_stage_and_city_failures_are_independent(self):
        with patch.object(d, "Storage", return_value=MagicMock()), patch.object(d, "refresh_city", side_effect=[d.StorageError("offline"),None]), patch.object(d, "refresh_atlas") as atlas:
            result=d.refresh(include_atlas=True,scheduled_slot=5)
        atlas.assert_called_once()
        self.assertEqual(result,{"sf":"offline","chicago":"saved_and_verified",d.scheduled_atlas_view(5):"saved_and_verified"})

    def test_manual_city_refresh_does_not_touch_atlas(self):
        with patch.object(d, "Storage", return_value=MagicMock()), patch.object(d, "refresh_city"), patch.object(d, "refresh_atlas") as atlas:
            self.assertEqual(set(d.refresh()),{"sf","chicago"})
        atlas.assert_not_called()

if __name__=="__main__":
    unittest.main()
