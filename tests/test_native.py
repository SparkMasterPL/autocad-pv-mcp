import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from autocad_pv_mcp.drawing import demo
from autocad_pv_mcp.layout import compare
from autocad_pv_mcp.native import check_result, native_export


class NativeTests(unittest.TestCase):
    def setUp(self):
        self.plan = compare(demo(), 1134, 1762, 450, 600, 300, 20, 40)[0]

    def test_accept_utf16_and_ascii(self):
        for codec in ("ascii", "utf-16-le"):
            check_result("PVMCP_RESULT=4,1,2,80!".encode(codec), self.plan)

    def test_missing_or_inconsistent(self):
        for raw in (b"", b"PVMCP_RESULT=6,1,2,80!", b"PVMCP_RESULT=4,1,2,79!",
                    b"PVMCP_RESULT=4,1,2,80! PVMCP_RESULT=4,0,2,80!"):
            with self.assertRaises(ValueError):
                check_result(raw, self.plan)

    def test_corrupt_file(self):
        def fake(exe, src, script):
            src.with_suffix(".dwg").write_bytes(b"bad")
        with tempfile.TemporaryDirectory() as d, patch("autocad_pv_mcp.native._run", fake):
            with self.assertRaises(ValueError):
                native_export(self.plan, d, "unused")

    @unittest.skipUnless(sys.platform == "win32" and os.getenv("PV_TEST_CONSOLE"),
                         "Set PV_TEST_CONSOLE to enable licensed Autodesk integration")
    def test_autocad(self):
        with tempfile.TemporaryDirectory(prefix="pv test ") as d:
            folder = native_export(self.plan, d, Path(os.environ["PV_TEST_CONSOLE"]))
            self.assertTrue((Path(d) / folder / "layout.dwg").is_file())
