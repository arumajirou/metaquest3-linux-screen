import unittest
from sandbox_audit import inspect, ancestry
import os
class TestAudit(unittest.TestCase):
    def test_amd(self):
        self.assertTrue(inspect('openat(1,"/dev/dri/renderD129",0) = 3</dev/dri/renderD129<char 226:129>>')["passed"])
    def test_nvidia_fd(self):
        result=inspect('3</dev/dri/renderD129<char 226:129>> SCM_RIGHTS [4</dev/dri/renderD128<char 226:128>>]')
        self.assertFalse(result["passed"])
        self.assertIn(("/dev/dri/renderD129",226,129),result["devices"])
        self.assertIn(("/dev/dri/renderD128",226,128),result["unexpected"])
        self.assertEqual(result["nvidia_fd_records"],1)
        self.assertEqual(result["scm_rights_records"],1)
    def test_unclassified_nvidia(self):
        result=inspect('3</dev/dri/renderD129<char 226:129>> SCM_RIGHTS [4</dev/nvidia0>]')
        self.assertFalse(result["passed"])
        self.assertEqual(result["nvidia_fd_records"],1)
    def test_failed_open_is_not_fd(self):
        result=inspect('3</dev/dri/renderD129<char 226:129>>\nopenat(AT_FDCWD,"/dev/dri/renderD128",O_RDWR) = -1 ENOENT')
        self.assertTrue(result["passed"])
        self.assertEqual(result["nvidia_fd_records"],0)
    def test_missing(self):
        self.assertFalse(inspect("")["passed"])
    def test_ancestry(self):
        self.assertTrue(ancestry(os.getpid(),os.getpid()))
