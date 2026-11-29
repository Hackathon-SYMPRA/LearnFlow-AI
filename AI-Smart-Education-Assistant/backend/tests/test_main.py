import unittest
from fastapi.testclient import TestClient
from app.main import app


class TestMainAppAndSecurity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_root_and_health_endpoints(self):
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        health = self.client.get("/health")
        self.assertEqual(health.status_code, 200)

    def test_openapi_routes_registered(self):
        schema = app.openapi()
        paths = schema.get("paths", {})
        expected_paths = [
            "/api/v1/auth/login",
            "/api/v1/auth/register",
            "/api/v1/auth/token",
            "/api/v1/auth/logout",
            "/api/v1/auth/refresh",
            "/api/v1/documents/",
            "/api/v1/subjects/",
            "/api/v1/subjects/recent",
            "/api/v1/analytics/overview",
            "/api/v1/notifications/",
            "/api/v1/settings/",
            "/api/v1/ai/agent/intent",
            "/api/v1/monitoring/system",
        ]
        for path in expected_paths:
            self.assertIn(path, paths, f"Missing expected OpenAPI path: {path}")

    def test_protected_routes_require_authentication(self):
        protected_gets = [
            "/api/v1/users/me",
            "/api/v1/subjects",
            "/api/v1/documents",
            "/api/v1/analytics/overview",
            "/api/v1/monitoring/system",
            "/api/v1/notifications",
            "/api/v1/settings",
        ]
        for path in protected_gets:
            res = self.client.get(path)
            self.assertEqual(res.status_code, 401, f"{path} returned {res.status_code} instead of 401")

        ai_res = self.client.post(
            "/api/v1/ai/agent/intent",
            json={"transcript": "open quiz", "current_page": "/dashboard"},
        )
        self.assertEqual(ai_res.status_code, 401)


if __name__ == "__main__":
    unittest.main()
