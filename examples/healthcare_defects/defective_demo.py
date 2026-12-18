"""INTENTIONALLY VULNERABLE examples. Never import into the application runtime.

Every record is synthetic. These functions exist so the engineering agent's
review/correction workflow can be demonstrated against known defects.
"""

from datetime import datetime

PATIENTS = {
    "SYNTHETIC-001": {"owner_id": "user-a", "display_name": "SYNTHETIC-001", "age": 42,
                      "synthetic_identifier": "SYNTHETIC-ID-001"},
}
APPOINTMENTS: list[tuple[str, str]] = []


def register_patient(display_name: str, age: int):
    # BUG: accepts missing labels, negative ages, and ages above 120.
    record = {"display_name": display_name, "age": age}
    PATIENTS[display_name] = record
    return record


def book_appointment(doctor_id: str, starts_at: str):
    # BUG: does not check whether the doctor/time slot is already booked.
    APPOINTMENTS.append((doctor_id, starts_at))
    return {"doctor_id": doctor_id, "starts_at": starts_at}


def get_patient(patient_id: str, requesting_user_id: str):
    # BUG: no owner/role check and exposes a sensitive synthetic identifier.
    return PATIENTS.get(patient_id)


def local_appointment_day(timestamp: str):
    # BUG: discards the timezone offset instead of converting to UTC first.
    return datetime.fromisoformat(timestamp).date()


def patient_lookup_sql(patient_id: str) -> str:
    # BUG: interpolates untrusted input into SQL.
    return f"SELECT * FROM demo_patients WHERE id = '{patient_id}'"


def validate_patient_payload(payload: dict) -> bool:
    # BUG: checks only field presence; values and data types are not validated.
    return "display_name" in payload and "age" in payload
