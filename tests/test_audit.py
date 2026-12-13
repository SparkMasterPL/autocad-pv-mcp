import unittest

from autocad_pv_mcp.audit import audit, Existing


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.data = Existing(groups=[dict(surface="ground", modules=16, module_wp=510),
                                    dict(surface="facade", modules=9, module_wp=390)],
                             drawing_modules=25, declared_wp=11670, expected_strings=3)
        self.ref = dict(summary=dict(field_count=2, declared_modules=25,
                                     module_fields=[dict(count="16"), dict(count="9")]),
                        wiring=dict(status="matched", module_records=25, unique_assigned_modules=25,
                                    inverters=1, trackers=2, strings=3,
                                    string_layout=[[1, 1, 1, 8], [1, 1, 2, 8], [1, 2, 1, 9]]))

    def test_multiple_fields(self):
        s = audit(self.data, self.ref)
        self.assertEqual(s["flags"], [])
        self.assertEqual(s["surface_wp"], dict(ground=8160, facade=3510))
        self.assertEqual(s["multi_string_trackers"], 1)
        self.assertEqual(s["string_histogram"], {8: 2, 9: 1})

    def test_not_covered(self):
        out = audit(self.data)
        self.assertIsNone(out["strings"])
        self.assertEqual(out["flags"], ["NO_STRING_LENGTHS"])

    def test_conflicting_documents(self):
        model = self.data.model_copy(update=dict(drawing_modules=24, declared_wp=13500,
                                                  string_lengths=[6, 9]))
        self.assertEqual(audit(model)["flags"], ["CAD_COUNT", "DECLARED_POWER",
                                                 "STRING_MODULE_COUNT", "STRING_COUNT"])
        self.assertIn("STRING_ORDER_OR_LENGTH", audit(model, self.ref)["flags"])

    def test_invalid_assignments(self):
        for changes in (dict(unique_assigned_modules=24), dict(trackers=3),
                        dict(string_layout=[[1, 1, 1, 8], [1, 1, 1, 8], [1, 2, 1, 9]])):
            ref = dict(self.ref, wiring=dict(self.ref["wiring"], **changes))
            with self.assertRaises(ValueError):
                audit(self.data, ref)

    def test_mixed_sizes(self):
        model = self.data.model_copy(update=dict(string_lengths=[9, 8, 8]))
        self.assertEqual(audit(model)["flags"], [])
        self.assertEqual(audit(model, self.ref)["flags"], ["STRING_ORDER_OR_LENGTH"])
