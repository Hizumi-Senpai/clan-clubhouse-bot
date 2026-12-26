import os
import subprocess
import sys
import unittest

SHOW = "from scroll import clan_details as c; print(c.CLAN, c.COMMAND, c.SCROLL, c.MOTTO, sep='|')"


def details(**settings):
    """Reads the settings in a fresh Python, as the bot does when it starts."""
    clean = {key: value for key, value in os.environ.items() if key not in ("CLAN_NAME", "COMMAND", "MOTTO")}
    return subprocess.run([sys.executable, "-c", SHOW], env={**clean, **settings}, capture_output=True, text=True)


class ClanDetailsTest(unittest.TestCase):
    def test_zero_worries(self):
        found = details(CLAN_NAME="Zero Worries", COMMAND="ZW", MOTTO="All the news, zero worries")
        self.assertEqual("Zero Worries|zw|The Zero Worries Scroll|All the news, zero worries", found.stdout.strip())

    def test_works_when_left_empty(self):
        self.assertTrue(details(CLAN_NAME="", COMMAND="", MOTTO="").stdout.startswith("Clan|clan|The Clan Scroll|"))

    def test_explains_a_bad_command(self):
        found = details(COMMAND="/zero worries")
        self.assertNotEqual(0, found.returncode)
        self.assertIn("COMMAND in .env", found.stderr)


if __name__ == "__main__":
    unittest.main()
