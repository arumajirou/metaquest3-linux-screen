import unittest
from endurance_policy import BASE, CANDIDATES, assess, choose_confirmed, classify, assess_long

class PolicyTest(unittest.TestCase):
    def report(self):
        return dict(status="VERIFIED",gpu_busy_mean=80,gpu_samples=[80]*75,streams=[
            dict(index=i,unique_output_fps=45 if i==2 else 16,dmabuf_verified=True,
                 va_memory_negotiated=True,latency={"running_time":{"combined":{"p95_ms":25,"coverage":.9}}})
            for i in range(1,7)])
    def test_pass(self):
        self.assertTrue(assess(self.report(),BASE)["accepted"])
    def test_gpu(self):
        r=self.report();r["gpu_busy_mean"]=86
        self.assertFalse(assess(r,BASE)["accepted"])
    def test_missing(self):
        r=self.report();r["streams"][1]["latency"]={}
        self.assertFalse(assess(r,BASE)["accepted"])
    def test_repeats(self):
        a=assess(self.report(),BASE)
        self.assertIsNone(choose_confirmed([(BASE,[a,a])]))
        self.assertIsNotNone(choose_confirmed([(BASE,[a,a,a])]))
    def test_bounds(self):
        self.assertEqual(len(set(CANDIDATES)),8)

    def test_feasible_replacement(self):
        a=assess(self.report(),BASE)
        a["config"]=[16,100,8000,2000]
        self.assertEqual(classify(a,None),"FEASIBLE_REPLACEMENT")
        self.assertEqual(classify(None,None),"NO_SAFE_CONFIG")
    def test_long_missing_evidence(self):
        self.assertFalse(assess_long(self.report(),BASE,60)["accepted"])
