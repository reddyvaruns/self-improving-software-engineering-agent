import unittest
import hashlib
import hmac
import json
import time

from app.security import _b64, decode_token, hash_password, issue_token, token_identifier, verify_password


class AuthenticationPrimitiveTests(unittest.TestCase):
    def test_password_hash_is_salted_and_verifiable(self):
        first = hash_password("correct horse battery staple")
        second = hash_password("correct horse battery staple")
        self.assertNotEqual(first, second)
        self.assertTrue(verify_password("correct horse battery staple", first))
        self.assertFalse(verify_password("incorrect", first))

    def test_signed_token_round_trip_and_tamper_rejection(self):
        token = issue_token("user-1", "engineer", "test-only-signing-secret", 60)
        self.assertEqual(decode_token(token, "test-only-signing-secret")["sub"], "user-1")
        with self.assertRaises(ValueError):
            decode_token(token + "x", "test-only-signing-secret")

    def test_password_policy_rejects_short_values(self):
        with self.assertRaises(ValueError):
            hash_password("too-short")

    def test_password_verification_rejects_unbounded_work_factor(self):
        self.assertFalse(verify_password("anything", "pbkdf2_sha256$999999999$YWJj$YWJj"))

    def test_expired_and_oversized_tokens_are_rejected(self):
        with self.assertRaises(ValueError):
            decode_token(issue_token("user-1", "engineer", "test-secret", -1), "test-secret")
        with self.assertRaises(ValueError):
            decode_token("x" * 8193, "test-secret")

    def test_still_valid_legacy_token_has_stable_revocation_identifier(self):
        secret = "legacy-test-secret"
        header = _b64(json.dumps({"alg":"HS256","typ":"JWT"}).encode())
        claims = _b64(json.dumps({"sub":"user-1","role":"engineer","iat":int(time.time()),"exp":int(time.time())+60}).encode())
        signature = _b64(hmac.new(secret.encode(), f"{header}.{claims}".encode(), hashlib.sha256).digest())
        token = f"{header}.{claims}.{signature}"
        decoded = decode_token(token, secret)
        self.assertNotIn("jti", decoded)
        self.assertEqual(token_identifier(token, decoded), token_identifier(token, decoded))


if __name__ == "__main__":
    unittest.main()
