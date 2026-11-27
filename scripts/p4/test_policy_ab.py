import unittest
from policy_ab_policy import Policy,settings
from policy_ab_metrics import phase_stats
class TestAB(unittest.TestCase):
    def test_both(self):
        for config in ((10,85,75,30,10),(5,85,70,10,10)):
            p=Policy(config)
            for i in range(160): p.update(i/5,95)
            self.assertEqual(p.profile,"DEGRADED")
            for i in range(160,600): p.update(i/5,60)
            self.assertEqual(p.profile,"NORMAL")
    def test_missing(self):
        with self.assertRaises(RuntimeError): Policy().update(0,None)
    def test_metrics(self):
        e={"source":[(1,1,1,1,1)],"input":[(1.005,1,1,1,1)],"output":[(1.01,1,100,1,1)]}
        r=phase_stats(e,0,2)
        self.assertAlmostEqual(r["combined"]["p95_ms"],10)
        self.assertEqual(r["fps"],.5)
    def test_invalid_config(self):
        with self.assertRaises(AssertionError): Policy((5,85,84,10,10))
    def test_settings(self):
        self.assertEqual(settings("NORMAL",True),(16,8000))
