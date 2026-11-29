import unittest
from unittest.mock import AsyncMock, patch
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.main import app
from app.core.security import (
    create_access_token,
    create_refresh_token,
    get_password_hash,
    is_token_revoked_in_memory,
    mark_token_revoked,
    verify_password,
)
from app.models.user import UserCreate


class TestAuthAndSecurity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_login_missing_fields_returns_422(self):
        response = self.client.post("/api/v1/auth/login", json={"email": "onlyemail@example.com"})
        self.assertEqual(response.status_code, 422)

    def test_password_hashing_and_bounds(self):
        pw = "ValidPass_123+"
        hashed = get_password_hash(pw)
        self.assertTrue(verify_password(pw, hashed))
        self.assertFalse(verify_password("WrongPass_123+", hashed))
        self.assertFalse(verify_password("", hashed))
        self.assertFalse(verify_password(None, hashed))
        self.assertFalse(verify_password("x" * 73, hashed))
        with self.assertRaises(ValueError):
            get_password_hash("x" * 73)

    def test_user_create_password_strength_validation(self):
        user = UserCreate(
            full_name="Alice Student",
            email="alice@example.com",
            password="Strong_Password-1+=",
            confirm_password="Strong_Password-1+=",
        )
        self.assertEqual(user.email, "alice@example.com")

        with self.assertRaises(ValidationError):
            UserCreate(
                full_name="Bob",
                email="bob@example.com",
                password="weak",
                confirm_password="weak",
            )

        with self.assertRaises(ValidationError):
            long_pw = "A1!" + ("x" * 72)
            UserCreate(
                full_name="Bob",
                email="bob@example.com",
                password=long_pw,
                confirm_password=long_pw,
            )

    def test_jwt_tokens_have_unique_jti_and_revocation(self):
        t1 = create_access_token("user-123")
        t2 = create_access_token("user-123")
        r1 = create_refresh_token("user-123")
        self.assertNotEqual(t1, t2)
        self.assertNotEqual(t1, r1)
        self.assertFalse(is_token_revoked_in_memory(t1))
        mark_token_revoked(t1)
        self.assertTrue(is_token_revoked_in_memory(t1))

    def test_refresh_rejects_revoked_token(self):
        r_tok = create_refresh_token("user-revoked")
        with patch("app.api.routers.auth.auth_service.is_token_revoked", AsyncMock(return_value=True)):
            res = self.client.post("/api/v1/auth/refresh", json={"refresh_token": r_tok})
            self.assertEqual(res.status_code, 401)


if __name__ == "__main__":
    unittest.main()
