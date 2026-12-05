import os
import re
import tempfile
import unittest


_test_database = tempfile.TemporaryDirectory()
_environment = {
    "DATABASE_PATH": os.environ.get("DATABASE_PATH"),
    "ADMIN_EMAIL": os.environ.get("ADMIN_EMAIL"),
    "ADMIN_PASSWORD": os.environ.get("ADMIN_PASSWORD"),
    "FIREBASE_DATABASE_URL": os.environ.get("FIREBASE_DATABASE_URL"),
}
os.environ["DATABASE_PATH"] = os.path.join(_test_database.name, "test.db")
os.environ["ADMIN_EMAIL"] = "owner@example.test"
os.environ["ADMIN_PASSWORD"] = "test-only-admin-password-123!"
os.environ["FIREBASE_DATABASE_URL"] = ""

import app as clinic

for _key, _value in _environment.items():
    if _value is None:
        os.environ.pop(_key, None)
    else:
        os.environ[_key] = _value


class AccessControlTests(unittest.TestCase):
    def setUp(self):
        clinic.request_limits.clear()
        self.admin = clinic.app.test_client()
        self.patient = clinic.app.test_client()
        with clinic.get_db() as db:
            db.execute("DELETE FROM sign_in_activity")
            db.execute("DELETE FROM clinic_devices")
            db.execute("DELETE FROM users WHERE email != 'owner@example.test'")
            db.execute("UPDATE users SET is_active = 1, role = 'admin' WHERE email = 'owner@example.test'")

    def csrf_token(self, client, path="/signin"):
        response = client.get(path)
        self.assertEqual(response.status_code, 200)
        match = re.search(rb'name="csrf_token" value="([^"]+)"', response.data)
        self.assertIsNotNone(match)
        return match.group(1).decode()

    def sign_in(self, client, email, password):
        token = self.csrf_token(client)
        return client.post(
            "/signin",
            data={"csrf_token": token, "email": email, "password": password},
            follow_redirects=False,
        )

    def register_patient(self, email="patient@example.test"):
        token = self.csrf_token(self.patient, "/signup")
        response = self.patient.post(
            "/signup",
            data={
                "csrf_token": token,
                "name": "Test Patient",
                "email": email,
                "password": "test-patient-password-123",
                "confirm_password": "test-patient-password-123",
                "role": "admin",
            },
        )
        self.assertEqual(response.status_code, 302)
        with clinic.get_db() as db:
            user = db.execute("SELECT id, role FROM users WHERE email = ?", (email,)).fetchone()
        self.assertEqual(user["role"], "patient")
        return user["id"]

    def test_public_signup_is_patient_and_patient_cannot_open_staff_dashboard(self):
        self.register_patient()
        self.assertEqual(self.sign_in(self.patient, "patient@example.test", "test-patient-password-123").status_code, 302)
        self.assertEqual(self.patient.get("/account").status_code, 200)
        self.assertEqual(self.patient.get("/admin").status_code, 403)
        with clinic.get_db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM sign_in_activity").fetchone()[0], 1)

    def test_admin_can_promote_patient_and_manage_manual_device_inventory(self):
        patient_id = self.register_patient()
        self.assertEqual(self.sign_in(self.admin, "owner@example.test", "test-only-admin-password-123!").status_code, 302)
        token = self.csrf_token(self.admin, "/admin")
        create = self.admin.post(
            "/admin/devices",
            data={
                "csrf_token": token,
                "name": "Dental X-ray",
                "category": "Imaging",
                "location": "Room 1",
                "status": "Active",
                "usage_hours": "12.5",
            },
        )
        self.assertEqual(create.status_code, 302)
        with clinic.get_db() as db:
            device_id = db.execute("SELECT id FROM clinic_devices").fetchone()["id"]
        update = self.admin.post(
            f"/admin/devices/{device_id}",
            data={"csrf_token": token, "status": "Maintenance", "usage_hours": "14"},
        )
        self.assertEqual(update.status_code, 302)
        admin_dashboard = self.admin.get("/admin")
        self.assertEqual(admin_dashboard.status_code, 200)
        self.assertIn(b"Dental X-ray", admin_dashboard.data)
        role_update = self.admin.post(
            f"/admin/users/{patient_id}",
            data={"csrf_token": token, "role": "staff", "is_active": "on"},
        )
        self.assertEqual(role_update.status_code, 302)
        staff_client = clinic.app.test_client()
        self.assertEqual(self.sign_in(staff_client, "patient@example.test", "test-patient-password-123").status_code, 302)
        dashboard = staff_client.get("/admin")
        self.assertEqual(dashboard.status_code, 200)
        self.assertIn(b"Appointment requests", dashboard.data)
        self.assertNotIn(b"Clinic equipment inventory", dashboard.data)
        staff_token = self.csrf_token(staff_client, "/admin")
        denied_device_write = staff_client.post(
            "/admin/devices",
            data={
                "csrf_token": staff_token,
                "name": "Staff-only attempt",
                "category": "Test",
                "location": "Room 2",
                "usage_hours": "0",
            },
        )
        self.assertEqual(denied_device_write.status_code, 403)
        with clinic.get_db() as db:
            device = db.execute("SELECT status, usage_hours FROM clinic_devices WHERE id = ?", (device_id,)).fetchone()
            self.assertEqual(db.execute("SELECT COUNT(*) FROM clinic_devices").fetchone()[0], 1)
        self.assertEqual(device["status"], "Maintenance")
        self.assertEqual(device["usage_hours"], 14)

    def test_admin_mutations_require_csrf_token(self):
        self.assertEqual(self.sign_in(self.admin, "owner@example.test", "test-only-admin-password-123!").status_code, 302)
        response = self.admin.post(
            "/admin/devices",
            data={"name": "Unauthorized device", "category": "Test", "location": "Room 2"},
        )
        self.assertEqual(response.status_code, 400)
        with clinic.get_db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM clinic_devices").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
