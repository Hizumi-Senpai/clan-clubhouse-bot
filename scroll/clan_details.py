"""What makes the bot yours. All of it comes from the .env file, so no code needs changing for another clan."""
import os
import re

CLAN = os.environ.get("CLAN_NAME", "").strip() or "Clan"
COMMAND = os.environ.get("COMMAND", "").strip().lower() or "clan"
MOTTO = os.environ.get("MOTTO", "").strip() or "All the news our members chose to share"
SCROLL = f"The {CLAN} Scroll"[:40]

if not re.fullmatch(r"[a-z0-9_-]{1,32}", COMMAND):
    raise SystemExit("COMMAND in .env can only use letters, numbers, - and _, with no spaces or slash.")
