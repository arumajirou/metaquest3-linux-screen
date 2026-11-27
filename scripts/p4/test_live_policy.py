import unittest
from live_policy import Policy, settings
class TestPolicy(unittest.TestCase):
    def test_overload_recovery(self):
        p=Policy()
        for i in range(160): p.update(i/5,95)
        self.assertEqual(p.profile,"DEGRADED")
        for i in range(160,600): p.update(i/5,60)
        self.assertEqual(p.profile,"NORMAL")
    def test_missing(self):
        with self.assertRaises(RuntimeError): Policy().update(0,None)
    def test_gap(self):
        p=Policy();p.update(0,80)
        with self.assertRaises(RuntimeError): p.update(3,80)
    def test_settings(self):
        self.assertEqual(settings("NORMAL",True),(16,8000))
        self.assertEqual(settings("DEGRADED",False),(200,2000))
