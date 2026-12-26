"""Runs install.sh with stand-ins for Docker and the internet, so nothing real is touched."""
import base64
import os
import re
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).parent.parent
APP = "123456789012345678"
TOKEN = base64.b64encode(APP.encode()).decode().rstrip("=") + ".abcdef.made-up-for-this-test"

DOCKER = """#!/bin/bash
echo "docker $*" >> "$LOG"
case "$1" in
  logs) [ -n "${NO_SIGN_IN:-}" ] && echo "something broke" || echo "Signed in as Scroll" ;;
esac
"""
CURL = """#!/bin/bash
echo "curl $*" >> "$LOG"
case "$*" in
  *discord.com*) if grep -q made-up-for-this-test; then printf 200; else printf 401; fi ;;
  *) tar -cz -C "$(dirname "$ROOT")" "$(basename "$ROOT")/Dockerfile" ;;
esac
"""


class InstallTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        tools = self.home / "tools"
        tools.mkdir()
        for name, text in (("docker", DOCKER), ("curl", CURL)):
            (tools / name).write_text(text)
            (tools / name).chmod(0o755)
        self.folder, self.log = self.home / "clan", self.home / "log"

    def run_it(self, *answers, **settings):
        self.log.write_text("")
        env = {"PATH": f"{self.home / 'tools'}:{os.environ['PATH']}", "HOME": str(self.home), "FOLDER": str(self.folder),
               "LOG": str(self.log), "ROOT": str(ROOT), "PAUSE": "0", "CLAN_NAME": "Zero Worries", "COMMAND": "zw",
               "MOTTO": "All the news, zero worries", **settings}
        done = subprocess.run(["bash", str(ROOT / "install.sh")], input="".join(answer + "\n" for answer in answers),
                              env=env, capture_output=True, text=True, timeout=60)
        self.said, self.did = done.stdout + done.stderr, self.log.read_text()
        return done.returncode

    def settings(self):
        return dict(line.split("=", 1) for line in (self.folder / ".env").read_text().splitlines())

    def test_only_a_token_is_needed_to_try_it(self):
        self.assertEqual(0, self.run_it(TOKEN, ""), self.said if hasattr(self, "said") else "")
        self.assertEqual("Zero Worries", self.settings()["CLAN_NAME"])
        self.assertEqual("", self.settings()["PUBLIC_URL"])
        self.assertIn(f"client_id={APP}", self.said)
        self.assertIn("/zw setup", self.said)
        self.assertNotIn("cloudflared", self.did)

    def test_the_invite_has_the_right_permissions(self):
        self.run_it(TOKEN, "")
        bits = (10, 11, 15, 16, 49, 44, 33, 4, 28)
        self.assertEqual(sum(1 << bit for bit in bits), int(re.search(r"permissions=(\d+)", self.said)[1]))

    def test_with_an_address_and_a_tunnel(self):
        self.assertEqual(0, self.run_it(TOKEN, "clan.example.com/", "client-secret", "tunnel-token"))
        self.assertEqual("https://clan.example.com", self.settings()["PUBLIC_URL"])
        self.assertIn("https://clan.example.com/callback", self.said)
        self.assertIn("127.0.0.1:8095:8080", self.did)
        self.assertIn("cloudflared", self.did)

    def test_your_own_proxy_can_reach_it(self):
        self.assertEqual(0, self.run_it(TOKEN, "https://clan.example.com", "client-secret", ""))
        self.assertIn("0.0.0.0:8095:8080", self.did)
        self.assertNotIn("cloudflared", self.did)

    def test_running_it_again_keeps_every_answer(self):
        self.run_it(TOKEN, "https://clan.example.com", "client-secret", "tunnel-token")
        before = self.settings()
        self.assertEqual(0, self.run_it("", "", "", "", CLAN_NAME="", COMMAND="", MOTTO=""))
        self.assertEqual(before, self.settings())
        self.assertIn("cloudflared", self.did)

    def test_private_values_stay_private(self):
        self.run_it(TOKEN, "https://clan.example.com", "client-secret", "tunnel-token")
        for private in (TOKEN, "client-secret", "tunnel-token"):
            self.assertNotIn(private, self.said)
            self.assertNotIn(private, self.did)
        for name in (".env", "tunnel.env"):
            self.assertEqual(0o600, stat.S_IMODE((self.folder / name).stat().st_mode))

    def test_a_wrong_token_can_be_tried_again(self):
        self.assertEqual(0, self.run_it("wrong", TOKEN, ""))
        self.assertIn("didn't accept that token", self.said)

    def test_says_so_when_the_bot_does_not_start(self):
        self.assertNotEqual(0, self.run_it(TOKEN, "", NO_SIGN_IN="1"))
        self.assertIn("something broke", self.said)
        self.assertNotIn("The bot is running", self.said)

    def test_a_bad_address_changes_nothing(self):
        self.assertNotEqual(0, self.run_it(TOKEN, "not an address"))
        self.assertFalse((self.folder / ".env").exists())
        self.assertNotIn("docker run", self.did)


if __name__ == "__main__":
    unittest.main()
