import unittest

from vaapi_trace import inspect_trace

AMD = '1 openat(AT_FDCWD, "/dev/dri/renderD129", O_RDWR) = 5</dev/dri/renderD129<char 226:129>>'


class TraceTests(unittest.TestCase):
    def test_amd_directory(self):
        self.assertTrue(inspect_trace(AMD + '\n1 openat(AT_FDCWD, "/dev/dri", O_DIRECTORY) = 8</dev/dri>')["passed"])

    def test_nvidia(self):
        self.assertFalse(inspect_trace(AMD + '\n1 openat(AT_FDCWD, "/dev/nvidia0", O_RDWR) = 6</dev/nvidia0<char 195:0>>')["passed"])

    def test_wrong_minor(self):
        self.assertFalse(inspect_trace(AMD.replace("226:129", "226:128"))["passed"])

    def test_missing(self):
        self.assertFalse(inspect_trace("")["passed"])

    def test_unparsed(self):
        self.assertFalse(inspect_trace(AMD + '\n1 openat(...) = 7</dev/nvidia0>')["passed"])

    def test_failed_open(self):
        self.assertTrue(inspect_trace(AMD + '\n1 openat(AT_FDCWD, "/dev/nvidia0", O_RDWR) = -1 EACCES (Permission denied)')["passed"])


if __name__ == "__main__":
    unittest.main()
