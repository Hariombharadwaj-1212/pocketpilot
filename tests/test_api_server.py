import unittest

from api_server import password_hash, to_paise, token_digest, verify_password


class MoneyValidationTests(unittest.TestCase):
    def test_converts_valid_amounts_to_paise(self):
        self.assertEqual(to_paise("12.34", "Amount", allow_zero=False), 1234)
        self.assertEqual(to_paise(0, "Budget", allow_zero=True), 0)

    def test_rejects_invalid_amounts(self):
        for value in (
            True,
            "NaN",
            "-1",
            "1.001",
            "0",
            "999999999999999999999999999999",
            "1e-1000000",
        ):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    to_paise(value, "Amount", allow_zero=False)


class AuthenticationPrimitiveTests(unittest.TestCase):
    def test_password_hash_is_salted_and_verified(self):
        first = password_hash("a-long-test-password")
        second = password_hash("a-long-test-password")
        self.assertNotEqual(first, second)
        self.assertTrue(verify_password("a-long-test-password", first))
        self.assertFalse(verify_password("incorrect-password", first))

    def test_session_token_is_stored_as_a_digest(self):
        token = "random-session-token"
        self.assertEqual(len(token_digest(token)), 64)
        self.assertNotEqual(token_digest(token), token)


if __name__ == "__main__":
    unittest.main()
