import unittest

from app.security import decode_token, hash_password, issue_token, verify_password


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


if __name__ == "__main__":
    unittest.main()
