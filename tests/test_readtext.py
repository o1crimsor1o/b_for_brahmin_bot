"""Setting the Tesseract path (readtext)."""
import unittest

import pytesseract

import readtext


class TesseractPath(unittest.TestCase):
    """tesseract_path_init()."""
    def setUp(self):
        """Put the real path back afterwards."""
        old = pytesseract.pytesseract.tesseract_cmd
        self.addCleanup(setattr, pytesseract.pytesseract, "tesseract_cmd", old)

    def test_one_call_sets_it_for_the_whole_process(self):
        """The path reaches pytesseract itself."""
        readtext.tesseract_path_init("/opt/tess/bin/tesseract")
        self.assertEqual(pytesseract.pytesseract.tesseract_cmd, "/opt/tess/bin/tesseract")

    def test_empty_keeps_the_current_one(self):
        """An empty path changes nothing."""
        readtext.tesseract_path_init("/a/tesseract")
        readtext.tesseract_path_init("")
        self.assertEqual(pytesseract.pytesseract.tesseract_cmd, "/a/tesseract")
