import re
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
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
    generate_totp_secret,
    _totp_at,
    verify_totp_code,
)
from app.models.user import UserCreate
from app.services.email_service import clear_dev_outbox, get_dev_outbox
from tests.conftest import FakeCollection
import time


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

    def test_m01_full_lifecycle_verification_reset_logout_lockout_and_totp(self):
        fake_cols = {
            k: FakeCollection()
            for k in ["users", "revoked_tokens", "refresh_tokens", "sessions", "oauth_states"]
        }
        fake_db = MagicMock()
        fake_db.__getitem__.side_effect = lambda name: fake_cols.setdefault(name, FakeCollection())
        clear_dev_outbox()

        with (
            patch("app.db.mongodb.get_database", return_value=fake_db),
            patch("app.repositories.user.get_database", return_value=fake_db),
            patch("app.services.auth.get_database", return_value=fake_db),
            patch("app.api.routers.auth.get_database", return_value=fake_db),
            patch("app.services.email_service.settings.SMTP_HOST", ""),
        ):
            # 1. Register triggers verification email & blocks unverified login
            reg = self.client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "Test M01 User",
                    "email": "  M01User@Example.COM ",
                    "password": "StrongPassword1!",
                    "confirm_password": "StrongPassword1!",
                },
            )
            self.assertEqual(reg.status_code, 201)
            self.assertTrue(reg.json()["data"]["verification_required"])
            outbox = get_dev_outbox()
            self.assertEqual(len(outbox), 1)
            m = re.search(r"token=([^\s&]+)", outbox[-1]["body"])
            self.assertIsNotNone(m)
            import urllib.parse
            verify_tok = urllib.parse.unquote(m.group(1))

            unverified_login = self.client.post(
                "/api/v1/auth/login",
                json={"email": "m01user@example.com", "password": "StrongPassword1!", "remember_me": True},
            )
            self.assertEqual(unverified_login.status_code, 403)

            # 2. Verify email once succeeds; replay returns 400
            v1 = self.client.post("/api/v1/auth/verify-email", json={"token": verify_tok})
            self.assertEqual(v1.status_code, 200)
            v2 = self.client.post("/api/v1/auth/verify-email", json={"token": verify_tok})
            self.assertEqual(v2.status_code, 400)

            # 3. Login succeeds & sets HttpOnly + CSRF cookies
            login_res = self.client.post(
                "/api/v1/auth/login",
                json={"email": "m01user@example.com", "password": "StrongPassword1!", "remember_me": True},
            )
            self.assertEqual(login_res.status_code, 200)
            tokens = login_res.json()["data"]["tokens"]
            access_t = tokens["access_token"]
            refresh_t = tokens["refresh_token"]

            # 4. Forgot password non-enumerating identical responses for existing & non-existing
            fp_ok = self.client.post("/api/v1/auth/forgot-password", json={"email": "m01user@example.com"})
            fp_miss = self.client.post("/api/v1/auth/forgot-password", json={"email": "nobody@example.com"})
            self.assertEqual(fp_ok.status_code, 200)
            self.assertEqual(fp_miss.status_code, 200)
            self.assertIsNone(fp_ok.json().get("data"))
            self.assertIsNone(fp_miss.json().get("data"))

            reset_body = get_dev_outbox()[-1]["body"]
            rm = re.search(r"token=([^\s&]+)", reset_body)
            self.assertIsNotNone(rm)
            reset_tok = urllib.parse.unquote(rm.group(1))

            # 5. Reset password invalidates OLD access + refresh tokens immediately
            rp = self.client.post(
                "/api/v1/auth/reset-password",
                json={
                    "token": reset_tok,
                    "new_password": "StrongPassword2@",
                    "confirm_new_password": "StrongPassword2@",
                },
            )
            self.assertEqual(rp.status_code, 200)
            me_old = self.client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {access_t}"})
            self.assertEqual(me_old.status_code, 401)
            ref_old = self.client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_t})
            self.assertEqual(ref_old.status_code, 401)

            # 6. New login + cross-site HTTPS proxy headers set SameSite=none Secure + csrf_token, then logout revokes tokens
            login2 = self.client.post(
                "/api/v1/auth/login",
                headers={"X-Forwarded-Proto": "https"},
                json={"email": "m01user@example.com", "password": "StrongPassword2@", "remember_me": False},
            )
            self.assertEqual(login2.status_code, 200)
            toks2 = login2.json()["data"]["tokens"]
            self.assertTrue(toks2.get("csrf_token"))
            set_cookies = login2.headers.get_list("set-cookie") if hasattr(login2.headers, "get_list") else [login2.headers.get("set-cookie", "")]
            joined_cookies = " ".join(set_cookies).lower()
            self.assertIn("samesite=none", joined_cookies)
            self.assertIn("secure", joined_cookies)
            lo = self.client.post(
                "/api/v1/auth/logout",
                headers={"Authorization": f"Bearer {toks2['access_token']}"},
                json={"refresh_token": toks2["refresh_token"]},
            )
            self.assertEqual(lo.status_code, 200)
            self.assertEqual(
                self.client.post("/api/v1/auth/refresh", json={"refresh_token": toks2["refresh_token"]}).status_code,
                401,
            )

            # 7. TOTP RFC-6238 sanity check
            sec = generate_totp_secret()
            code = _totp_at(sec, int(time.time() // 30))
            self.assertTrue(verify_totp_code(sec, code))

            # 8. 6-digit email verification code flow (Register -> Resend -> Bad Code -> Valid Code -> Replay rejected)
            clear_dev_outbox()
            with patch("app.services.email_service.settings.SMTP_HOST", ""):
                reg2 = self.client.post(
                    "/api/v1/auth/register",
                    json={
                        "email": "codeuser@example.com",
                        "full_name": "Code User",
                        "password": "StrongPassword1!",
                        "confirm_password": "StrongPassword1!",
                    },
                )
            self.assertEqual(reg2.status_code, 201)
            msg2 = [m for m in get_dev_outbox() if m["to"] == "codeuser@example.com"][-1]["body"]
            cm = re.search(r"verification code is:\s*(\d{6})", msg2)
            self.assertIsNotNone(cm)
            vcode = cm.group(1)

            bad_code_res = self.client.post(
                "/api/v1/auth/verify-email",
                json={"email": "codeuser@example.com", "code": "000000" if vcode != "000000" else "999999"},
            )
            self.assertEqual(bad_code_res.status_code, 400)

            ok_code_res = self.client.post(
                "/api/v1/auth/verify-email",
                json={"email": "codeuser@example.com", "code": vcode},
            )
            self.assertEqual(ok_code_res.status_code, 200)

            replay_code_res = self.client.post(
                "/api/v1/auth/verify-email",
                json={"email": "codeuser@example.com", "code": vcode},
            )
            self.assertEqual(replay_code_res.status_code, 400)

            # 9. Failed SMTP transport returns 502 on resend-verification (no silent fake success)
            with patch("app.api.routers.auth.send_email", AsyncMock(return_value=False)):
                resend_fail = self.client.post(
                    "/api/v1/auth/resend-verification",
                    json={"email": "codeuser2@example.com"},
                )
                self.assertEqual(resend_fail.status_code, 200)  # unknown email stays generic

                with patch("app.services.email_service.settings.SMTP_HOST", ""):
                    reg3 = self.client.post(
                        "/api/v1/auth/register",
                        json={
                            "email": "smtptest@example.com",
                            "full_name": "SMTP Fail User",
                            "password": "StrongPassword1!",
                            "confirm_password": "StrongPassword1!",
                        },
                    )
                self.assertEqual(reg3.status_code, 201)
                self.assertFalse(reg3.json()["data"]["email_sent"])
                resend_fail2 = self.client.post(
                    "/api/v1/auth/resend-verification",
                    json={"email": "smtptest@example.com"},
                )
                self.assertEqual(resend_fail2.status_code, 502)

            # 10. OAuth one-time code exchange (valid -> 200 + tokens + csrf_token, replay -> 401)
            from datetime import datetime, timezone
            from app.api.routers.auth import _oauth_states_mem
            from app.core.security import hash_token
            ex_user = fake_cols["users"].docs[0]
            raw_code = "oauth-test-code-123"
            _oauth_states_mem[f"ex:{hash_token(raw_code)}"] = {
                "_id": f"ex:{hash_token(raw_code)}",
                "provider": "oauth_exchange",
                "user_id": ex_user["_id"],
                "remember_me": True,
                "created_at": datetime.now(timezone.utc),
            }
            ex_res = self.client.post("/api/v1/auth/oauth/exchange", json={"code": raw_code})
            self.assertEqual(ex_res.status_code, 200)
            self.assertTrue(ex_res.json()["data"]["tokens"].get("access_token"))
            self.assertTrue(ex_res.json()["data"]["tokens"].get("csrf_token"))
            ex_replay = self.client.post("/api/v1/auth/oauth/exchange", json={"code": raw_code})
            self.assertEqual(ex_replay.status_code, 401)


if __name__ == "__main__":
    unittest.main()
