"""The clan server: the join page in a browser, and the live connection for the plugin.

Site holds all the behaviour and knows nothing about the network, so it can be tested on its own. serve() at the
bottom puts it on the web.
"""
import hmac
import json
import logging
import secrets
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from html import escape
from urllib.parse import urlencode

from . import clan, wire
from .clan_details import COMMAND
from .store import NameTaken

log = logging.getLogger("scroll.web")
COOKIE = "clan_join"
MAX_BODY = 64 * 1024
EVERY = 120  # How often plugins check in, in seconds
NEWS_EVERY = 600  # How often they send news on an ordinary day
OLDEST_NOTICE = 30 * 60
MOMENT_GAP = 600  # At most one line this often about any one member

SHARES = [
    ("drops", "Drops", "Item, value and where it came from. Never loot from players."),
    ("pets", "Pets", "New pets and duplicates"),
    ("collectionLog", "Collection log", "New items in your log"),
    ("levels", "Level-ups", "From level 90, or the level you pick in the plugin"),
    ("xp", "XP gained", "How much you gained in each skill. Never your totals."),
    ("quests", "Quests", "Quests you complete"),
    ("achievements", "Achievements", "Combat tasks and diaries"),
    ("kills", "Boss kills", "How many of each boss. Counts for events and bounties."),
    ("deaths", "Deaths", "How many. Never where, or who did it."),
]
SHOWS = [
    ("showEvents", "Event reminders", "\"Barrows mass starts in 15 minutes\""),
    ("showBounties", "Bounties", "New ones, and who claimed them"),
    ("showMoments", "Clan moments", "Big drops, pets and 99s from members who announce theirs"),
]
LIVE = ("live", "Announce my big moments", "Shows yours in the chat box of clanmates who use the plugin")
CHOICES = [key for key, _, _ in SHARES + SHOWS + [LIVE]]


@dataclass
class Request:
    method: str
    path: str
    query: dict = field(default_factory=dict)
    form: dict = field(default_factory=dict)
    body: bytes = b""
    cookie: str = ""
    token: str = ""
    address: str = ""


@dataclass
class Reply:
    status: int
    body: str = ""
    kind: str = "text/html"
    headers: dict = field(default_factory=dict)


class Limit:
    """Allows so many tries per address in a stretch of time."""

    def __init__(self, count, seconds):
        self.count, self.seconds, self.tries = count, seconds, defaultdict(deque)

    def allows(self, who, now):
        if len(self.tries) > 5000:
            self.tries = defaultdict(deque, {k: v for k, v in self.tries.items() if v and v[-1] > now - self.seconds})
        tries = self.tries[who]
        while tries and tries[0] <= now - self.seconds:
            tries.popleft()
        if len(tries) >= self.count:
            return False
        tries.append(now)
        return True


class Site:
    def __init__(self, store, public_url, client_id, sign_in, find_clan, filed):
        """
        sign_in(code, redirect) turns a Discord sign-in code into a user id, or None.
        find_clan(user) returns the guild whose member they are, or None.
        filed(guild) is called after news arrives, so bounties can be checked.
        """
        self.store, self.url, self.client_id = store, public_url.rstrip("/"), client_id
        self.sign_in, self.find_clan, self.filed = sign_in, find_clan, filed
        self.join_limit, self.api_limit, self.wrong_limit = Limit(10, 600), Limit(40, 60), Limit(20, 600)
        self.last_moment = {}

    async def answer(self, request, now=None):
        now = now or time.time()
        try:
            if request.path.startswith("/api/"):
                return await self._api(request, now)
            return await self._page(request, now)
        except Exception:
            log.exception("Could not answer %s %s", request.method, request.path)
            return Reply(500, _page("Something went wrong", "<p>Please try again in a minute.</p>"))

    # For the plugin

    async def _api(self, request, now):
        if request.method != "POST":
            return _json(405, error="post only")
        if len(request.body) > MAX_BODY:
            return _json(413, error="too much")
        try:
            data = json.loads(request.body or b"{}")
        except ValueError:
            data = None
        if not isinstance(data, dict):
            return _json(400, error="not valid")
        if request.path == "/api/join":
            return self._start_join(request, data, now)
        if request.path == "/api/joined":
            return self._joined(request, data, now)
        if request.path in ("/api/sync", "/api/leave"):
            member = self.store.by_token(request.token) if request.token else None
            if member is None:
                return _json(401, error="join again") if self.wrong_limit.allows(request.address, now) else _json(429, error="slow down")
            if not self.api_limit.allows(member["id"], now):
                return _json(429, error="slow down")
            if request.path == "/api/leave":
                self.store.remove_character(member["guild"], member["rsn"])
                return _json(200)
            return await self._sync(member, data, now)
        return _json(404, error="nothing here")

    def _start_join(self, request, data, now):
        name = data.get("character")
        if not wire.valid_character(name):
            return _json(400, error="not a character name")
        join = self.store.start_join(name, now) if self.join_limit.allows(request.address, now) else None
        if join is None:
            return _json(429, error="slow down")
        return _json(200, secret=join["secret"], code=join["code"], url=f"{self.url}/join/{join['id']}")

    def _joined(self, request, data, now):
        if not isinstance(data.get("secret"), str) or not self.api_limit.allows("join:" + request.address, now):
            return _json(429, error="slow down")
        state, join = self.store.finish_join(data["secret"], now)
        if state != "joined":
            return _json(202 if state == "waiting" else 410, state=state)
        paper = self.store.paper(join["guild"])
        return _json(200, state=state, token=join["token"], choices=join["choices"], character=join["rsn"], paper=paper["name"],
                     channel=f"https://discord.com/channels/{join['guild']}/{paper['news_channel']}",
                     seen=self.store.last_notice(join["guild"]))

    async def _sync(self, member, data, now):
        guild = member["guild"]
        live = data.get("live") is True
        if live != bool(member["live"]):
            self.store.set_live(member["id"], live)
        batch = wire.read_batch(member["id"], data, now)
        if batch and self.store.add_batch(guild, batch, now):
            if live:
                self._announce(member, batch.news, now)
            await self.filed(guild)
        seen = data.get("seen")
        latest = self.store.last_notice(guild)
        lines = self.store.notices(guild, seen, now - OLDEST_NOTICE, member["id"]) if isinstance(seen, int) and seen >= 0 else []
        busy = any(e["starts"] - 900 <= now <= e["ends"] + 900 for e in self.store.find("events", guild=guild, state="running"))
        return _json(200, seen=latest, every=EVERY, newsEvery=EVERY if busy else NEWS_EVERY,
                     lines=[{"kind": line["kind"], "text": line["text"]} for line in lines])

    def _announce(self, member, news, now):
        moments = [text for text in (clan.moment(member["rsn"], n) for n in news if n.at > now - OLDEST_NOTICE) if text]
        if moments and now - self.last_moment.get(member["id"], 0) >= MOMENT_GAP:
            self.last_moment[member["id"]] = now
            self.store.notice(member["guild"], "moment", moments[0], member["id"], now)

    # For the browser

    async def _page(self, request, now):
        parts = [part for part in request.path.split("/") if part]
        if len(parts) == 2 and parts[0] == "join":
            join = self.store.pending(parts[1], now)
            if not join or join["token"]:
                return Reply(410, _page("This link has run out", "<p>Press <b>Join</b> in the plugin again for a new one.</p>"))
            if request.method == "POST":
                return self._decide(request, join, now)
            return self._ask(request, join) if self._is_theirs(request, join) and join["user"] else self._welcome(join)
        if parts == ["login"] and request.method == "GET":
            return self._login(request, now)
        if parts == ["callback"] and request.method == "GET":
            return await self._callback(request, now)
        if parts == ["health"]:
            return Reply(200, "ok", "text/plain")
        return Reply(404, _page("Nothing here", "<p>To join, open RuneLite and press <b>Join</b> in the Clan Clubhouse panel.</p>"))

    @staticmethod
    def _is_theirs(request, join):
        """Only the browser that signed in may answer."""
        return bool(join["browser"]) and hmac.compare_digest(join["browser"].encode(), request.cookie.encode())

    def _welcome(self, join):
        return Reply(200, _page(f"Join as {join['rsn']}", f"""
            <p>Check that RuneLite shows this code. If it doesn't, close this page.</p>
            <p class="code">{escape(join['code'])}</p>
            <a class="button" href="/login?join={escape(join['id'])}">Sign in with Discord</a>
            <p class="small">This only tells us who you are on Discord. Nothing is shared until you choose it on the next page.</p>"""))

    def _login(self, request, now):
        join = self.store.pending(request.query.get("join", ""), now)
        if not join or join["token"]:
            return Reply(410, _page("This link has run out", "<p>Press <b>Join</b> in the plugin again for a new one.</p>"))
        browser = secrets.token_urlsafe(24)
        self.store.update_join(join["id"], browser=browser, user=None, guild=None)
        address = "https://discord.com/oauth2/authorize?" + urlencode({
            "client_id": self.client_id, "response_type": "code", "scope": "identify",
            "redirect_uri": f"{self.url}/callback", "state": f"{join['id']}.{browser}", "prompt": "none"})
        cookie = f"{COOKIE}={browser}; Path=/; Max-Age=600; HttpOnly; SameSite=Lax" + ("; Secure" if self.url.startswith("https") else "")
        return Reply(302, headers={"Location": address, "Set-Cookie": cookie})

    async def _callback(self, request, now):
        join_id, _, browser = request.query.get("state", "").partition(".")
        join = self.store.pending(join_id, now)
        if not join or not self._is_theirs(request, join) or not hmac.compare_digest(browser.encode(), request.cookie.encode()):
            return Reply(400, _page("That didn't work", "<p>Press <b>Join</b> in the plugin and try again.</p>"))
        code = request.query.get("code")
        user = await self.sign_in(code, f"{self.url}/callback") if code else None
        if user is None:
            return Reply(400, _page("Discord didn't sign you in", f'<p><a href="/join/{escape(join_id)}">Try again</a></p>'))
        guild = await self.find_clan(user)
        if guild is None:
            return Reply(403, _page("You're not in the clan's Discord yet", "<p>Join the Discord server first, then come back and try again.</p>"))
        self.store.update_join(join_id, user=user, guild=guild)
        return Reply(302, headers={"Location": f"/join/{join_id}"})

    def _ask(self, request, join):
        paper = self.store.paper(join["guild"])

        def boxes(items):
            return "".join(f'<label><input type="checkbox" name="{key}" value="1"><span><b>{escape(name)}</b><br>{escape(about)}</span></label>'
                           for key, name, about in items)

        return Reply(200, _page(f"Welcome, {join['rsn']}", f"""
            <p>Tick what you'd like, or press the first button to pick everything except deaths and announcements. You can
            change any of it later in the plugin.</p>
            <form method="post">
              <button name="all" value="1">Join with the usual choices</button>
              <h2>Share with {escape(paper['name'])}</h2>{boxes(SHARES)}
              <h2>Show me in the game chat box</h2>{boxes(SHOWS)}
              <h2>Be announced</h2>{boxes([LIVE])}
              <input type="hidden" name="check" value="{escape(join['browser'])}">
              <button name="join" value="1">Join with what I ticked</button>
            </form>
            <p class="small">Shared news may be printed in the scroll and used for clan events and bounties. It goes to the
            clan's own server, which isn't run or checked by RuneLite or Jagex. Run /{COMMAND} leave in Discord to delete it all.</p>"""))

    def _decide(self, request, join, now):
        if not self._is_theirs(request, join) or not join["user"] or not hmac.compare_digest(
                request.form.get("check", "").encode(), join["browser"].encode()):
            return Reply(400, _page("That didn't work", "<p>Press <b>Join</b> in the plugin and try again.</p>"))
        if "all" in request.form:
            choices = {key: key not in ("deaths", "live") for key in CHOICES}
        else:
            choices = {key: key in request.form for key in CHOICES}
        try:
            member = self.store.approve_join(join["id"], choices, now)
        except NameTaken:
            return Reply(409, _page("That name is taken", "<p>Someone else already joined with this character. If it's yours, ask the clan's staff.</p>"))
        if member is None:
            return Reply(410, _page("This link has run out", "<p>Press <b>Join</b> in the plugin again for a new one.</p>"))
        return Reply(200, _page("You're in!", "<p>Go back to RuneLite. It will finish by itself in a few seconds.</p>"))


def _json(status, **values):
    return Reply(status, json.dumps(values), "application/json")


def _page(title, body):
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)}</title><style>
body {{ margin: 0; background: #2b2118; color: #2e1e12; font: 18px/1.5 Georgia, "Times New Roman", serif; }}
main {{ max-width: 560px; margin: 24px auto; padding: 24px 28px; background: #f0e0ba; border: 3px double #c6962c; }}
h1 {{ margin: 0 0 12px; font-size: 30px; line-height: 1.2; }} h2 {{ margin: 28px 0 8px; font-size: 21px; color: #9c2418; }}
label {{ display: flex; gap: 12px; padding: 10px 0; border-top: 1px solid #cdb27a; cursor: pointer; }}
input[type=checkbox] {{ width: 22px; height: 22px; flex: none; margin: 3px 0 0; accent-color: #203e76; }}
button, .button {{ display: block; box-sizing: border-box; width: 100%; margin: 20px 0 8px; padding: 14px; background: #203e76;
  color: #fff; border: 0; font: bold 18px Georgia, serif; text-align: center; text-decoration: none; cursor: pointer; }}
button:focus-visible, .button:focus-visible, input:focus-visible {{ outline: 3px solid #9c2418; outline-offset: 2px; }}
.code {{ font-size: 44px; letter-spacing: 10px; text-align: center; margin: 12px 0; font-weight: bold; }} .small {{ font-size: 15px; }}
</style></head><body><main><h1>{escape(title)}</h1>{body}</main></body></html>"""


HEADERS = {
    "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
}


async def serve(site, port):
    """Puts the site on the web. Keep it behind a tunnel or proxy that adds https."""
    from aiohttp import web

    async def handle(raw):
        body = await raw.read()
        form = {}
        if raw.method == "POST" and raw.content_type == "application/x-www-form-urlencoded":
            form = {key: str(value) for key, value in (await raw.post()).items()}
        scheme, _, token = raw.headers.get("Authorization", "").partition(" ")
        reply = await site.answer(Request(
            raw.method, raw.path, dict(raw.query), form, body, raw.cookies.get(COOKIE, ""), token if scheme == "Bearer" else "",
            raw.headers.get("CF-Connecting-IP") or raw.remote or ""))
        return web.Response(status=reply.status, text=reply.body, content_type=reply.kind, headers={**HEADERS, **reply.headers})

    app = web.Application(client_max_size=MAX_BODY)
    app.router.add_route("*", "/{path:.*}", handle)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", port).start()
    return runner
