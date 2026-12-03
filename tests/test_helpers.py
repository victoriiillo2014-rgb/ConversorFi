import unittest

from conversor import extract_payload, safe_name


class HelperTests(unittest.TestCase):
    def test_extract_binary(self):
        self.assertEqual(extract_payload(b"abc"), (b"abc", None))

    def test_extract_huggingface_struct(self):
        self.assertEqual(extract_payload({"bytes": b"img", "path": "a.png"}), (b"img", "a.png"))

    def test_safe_name(self):
        self.assertEqual(safe_name("Straight Hair", "fallback"), "straight-hair")


if __name__ == "__main__":
    unittest.main()
