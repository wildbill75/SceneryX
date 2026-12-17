import os
import shutil
import tempfile
import unittest
from unittest import mock

import sx_log


class SxLogTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.env = mock.patch.dict(os.environ, {"APPDATA": self.tmp})
        self.env.start()
        sx_log._logger = None
        sx_log._counts.clear()
        import logging
        for h in list(logging.getLogger("sceneryx").handlers):
            logging.getLogger("sceneryx").removeHandler(h)
            h.close()

    def tearDown(self):
        import logging
        for h in list(logging.getLogger("sceneryx").handlers):
            logging.getLogger("sceneryx").removeHandler(h)
            h.close()
        sx_log._logger = None
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_writes_local_log_and_never_raises(self):
        try:
            raise PermissionError("locked file")
        except PermissionError as err:
            sx_log.swallowed("tests.example", err)
        path = os.path.join(self.tmp, "SceneryX", "logs", "sceneryx.log")
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("tests.example: PermissionError: locked file", text)
        sx_log.swallowed("tests.none")  # no exception object: still fine

    def test_rate_limited_per_place(self):
        for _ in range(sx_log.MAX_PER_CONTEXT + 30):
            sx_log.swallowed("tests.loop", ValueError("x"))
        path = os.path.join(self.tmp, "SceneryX", "logs", "sceneryx.log")
        with open(path, encoding="utf-8") as fh:
            self.assertEqual(fh.read().count("tests.loop: ValueError"), sx_log.MAX_PER_CONTEXT)
        self.assertEqual(sx_log.counts()["tests.loop"], sx_log.MAX_PER_CONTEXT + 30)


if __name__ == "__main__":
    unittest.main()
