import unittest
import warnings


def setUpModule_filter():
    warnings.simplefilter("ignore", ResourceWarning)


_orig = unittest.TestCase.run


def _run(self, result=None):
    warnings.simplefilter("ignore", ResourceWarning)
    return _orig(self, result)


unittest.TestCase.run = _run
