import unittest
from sandbox_audit import inspect, ancestry
import os
class TestAudit(unittest.TestCase):
    def test_amd(self):
        self.assertTrue(inspect('openat(1,"/dev/dri/renderD129",0) = 3</dev/dri/renderD129<char 226:129>>')["passed"])
    def test_nvidia_fd(self):
        self.assertFalse(inspect('3</dev/dri/renderD129<char 226:129>> SCM_RIGHTS [4</dev/dri/renderD128<char 226:128>>]')["passed"])
    def test_missing(self):
        self.assertFalse(inspect("")["passed"])
    def test_ancestry(self):
        self.assertTrue(ancestry(os.getpid(),os.getpid()))
