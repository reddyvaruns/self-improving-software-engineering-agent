import unittest
from datetime import date

from examples.healthcare_defects import defective_demo as buggy


def detect_known_defects() -> set[str]:
    found: set[str] = set()
    if buggy.register_patient("SYNTHETIC-BAD-AGE", -8)["age"] < 0:
        found.add("invalid_age_accepted")
    buggy.APPOINTMENTS.clear()
    buggy.book_appointment("SYNTHETIC-DOC-1", "2030-01-01T09:00:00+00:00")
    buggy.book_appointment("SYNTHETIC-DOC-1", "2030-01-01T09:00:00+00:00")
    if len(buggy.APPOINTMENTS) == 2:
        found.add("duplicate_slot_allowed")
    patient = buggy.get_patient("SYNTHETIC-001", "unauthorized-user")
    if patient:
        found.add("missing_patient_authorization")
    if patient and "synthetic_identifier" in patient:
        found.add("sensitive_field_exposed")
    if buggy.local_appointment_day("2030-01-01T00:30:00+10:00") != date(2029, 12, 31):
        found.add("timezone_offset_ignored")
    sql = buggy.patient_lookup_sql("' OR '1'='1")
    if "OR '1'='1" in sql:
        found.add("unsafe_sql_interpolation")
    if buggy.validate_patient_payload({"display_name": "", "age": -1}):
        found.add("incomplete_input_validation")
    return found


class HealthcareDefectDetectorTests(unittest.TestCase):
    def test_all_documented_defects_are_detectable(self):
        self.assertEqual(detect_known_defects(), {
            "invalid_age_accepted", "duplicate_slot_allowed", "missing_patient_authorization",
            "sensitive_field_exposed", "timezone_offset_ignored", "unsafe_sql_interpolation",
            "incomplete_input_validation",
        })


if __name__ == "__main__":
    unittest.main()
