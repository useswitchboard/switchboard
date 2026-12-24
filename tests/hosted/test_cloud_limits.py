"""The web server's limits (test_limits.py) hold for the hosted server's own addresses, too."""
import unittest

import hosted_setups
from inside import http


class TestCloudLimits(hosted_setups.OneBot, unittest.TestCase):
    def test_registering_an_app(self):
        for length, code in (("-1", 400), ("abc", 400), ("1e9", 400), (str(2 * 1024 * 1024), 413)):
            with self.subTest(length): self.assertEqual(http(self.base + "/register", b"", {"Content-Length": length}, "POST")[0], code)
        code, _, body = http(self.base + "/register", {"redirect_uris": ["https://x.test/cb"]}); self.assertEqual(code, 201, body)


if __name__ == "__main__":
    unittest.main()
