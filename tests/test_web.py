import asyncio
import json
import re
import time
import unittest
from urllib.parse import parse_qs, urlparse

from scroll.store import Store
from scroll.web import CHOICES, Request, Site

G = 1
PAPER = dict(name="The Zero Worries Scroll", news_channel=11, editor_channel=12, event_channel=13, editor_role=99, day=6, hour=18,
             timezone="America/Chicago", boss="Zulrah")


class WebTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store, self.filed = Store(":memory:"), []
        self.addCleanup(self.store.db.close)
        self.store.save_paper(G, **PAPER)

        async def sign_in(code, redirect):
            return {"good": 7, "other": 8, "outsider": 9}.get(code)

        async def find_clan(user):
            return G if user != 9 else None

        async def filed(guild):
            self.filed.append(guild)

        self.site, self.now = Site(self.store, "https://zw.example", 42, sign_in, find_clan, filed), time.time()

    async def post(self, path, data, token="", address="1"):
        reply = await self.site.answer(Request("POST", path, body=json.dumps(data).encode(), token=token, address=address), self.now)
        return reply.status, json.loads(reply.body)

    async def page(self, method, path, query=None, form=None, cookie=""):
        return await self.site.answer(Request(method, path, query or {}, form or {}, cookie=cookie), self.now)

    async def sign_in(self, join, code="good"):
        """Everything a browser does up to the page of choices. Returns its cookie."""
        login = await self.page("GET", "/login", {"join": join})
        cookie = re.search(r"clan_join=([^;]+)", login.headers["Set-Cookie"])[1]
        state = parse_qs(urlparse(login.headers["Location"]).query)["state"][0]
        return cookie, await self.page("GET", "/callback", {"state": state, "code": code}, cookie=cookie)

    async def join(self, name="Crab Fan", code="good", form=None):
        _, start = await self.post("/api/join", {"character": name})
        path = urlparse(start["url"]).path
        cookie, _ = await self.sign_in(path.rsplit("/", 1)[1], code)
        done = await self.page("POST", path, form={"check": cookie, **(form or {"all": "1"})}, cookie=cookie)
        return start, done, (await self.post("/api/joined", {"secret": start["secret"]}))

    async def test_joining(self):
        _, start = await self.post("/api/join", {"character": "Crab Fan"})
        path = urlparse(start["url"]).path
        self.assertIn(start["code"], (await self.page("GET", path)).body)
        self.assertEqual(202, (await self.post("/api/joined", {"secret": start["secret"]}))[0])
        cookie, back = await self.sign_in(path.rsplit("/", 1)[1])
        self.assertEqual((302, path), (back.status, back.headers["Location"]))
        page = (await self.page("GET", path, cookie=cookie)).body
        self.assertTrue(all(f'name="{key}"' in page for key in CHOICES))
        self.assertNotIn('value="1" checked', page)
        done = await self.page("POST", path, form={"check": cookie, "join": "1", "drops": "1", "showEvents": "1"}, cookie=cookie)
        self.assertIn("You're in", done.body.replace("&#x27;", "'"))
        status, joined = await self.post("/api/joined", {"secret": start["secret"]})
        self.assertEqual((200, "Crab Fan"), (status, joined["character"]))
        self.assertEqual({"drops", "showEvents"}, {key for key, on in joined["choices"].items() if on})
        self.assertEqual(200, (await self.post("/api/sync", {"seen": 0}, joined["token"]))[0])
        self.assertEqual(410, (await self.post("/api/joined", {"secret": start["secret"]}))[0], "the token is handed over once")

    async def test_usual_choices_leave_out_the_sensitive_ones(self):
        _, _, (_, joined) = await self.join()
        self.assertEqual({"deaths", "live"}, {key for key, on in joined["choices"].items() if not on})

    async def test_only_the_same_browser_can_finish(self):
        _, start = await self.post("/api/join", {"character": "Crab Fan"})
        path = urlparse(start["url"]).path
        cookie, _ = await self.sign_in(path.rsplit("/", 1)[1])
        for form, sent in (({"check": cookie, "all": "1"}, "stolen"), ({"check": "x", "all": "1"}, cookie), ({"all": "1"}, cookie)):
            self.assertEqual(400, (await self.page("POST", path, form=form, cookie=sent)).status)
        self.assertNotIn("Welcome", (await self.page("GET", path, cookie="stolen")).body)
        login = await self.page("GET", "/login", {"join": path.rsplit("/", 1)[1]})
        state = parse_qs(urlparse(login.headers["Location"]).query)["state"][0]
        self.assertEqual(400, (await self.page("GET", "/callback", {"state": state, "code": "good"}, cookie=cookie)).status)

    async def test_outsiders_and_name_thieves_are_turned_away(self):
        _, start = await self.post("/api/join", {"character": "Crab Fan"})
        _, back = await self.sign_in(urlparse(start["url"]).path.rsplit("/", 1)[1], "outsider")
        self.assertEqual(403, back.status)
        await self.join()
        _, done, (status, _) = await self.join("crab_fan", "other")
        self.assertEqual((409, 202), (done.status, status))

    async def test_joining_again_ends_the_old_connection(self):
        old = (await self.join())[2][1]["token"]
        new = (await self.join())[2][1]["token"]
        self.assertEqual(401, (await self.post("/api/sync", {}, old))[0])
        self.assertEqual(200, (await self.post("/api/sync", {}, new))[0])

    async def test_links_run_out(self):
        _, start = await self.post("/api/join", {"character": "Crab Fan"})
        self.now += 11 * 60
        self.assertEqual(410, (await self.page("GET", urlparse(start["url"]).path)).status)
        self.assertEqual(410, (await self.post("/api/joined", {"secret": start["secret"]}))[0])

    async def test_news_and_chat_lines(self):
        a, b = (await self.join())[2][1], (await self.join("Mole Man", "other"))[2][1]
        drop = {"k": "drop", "at": int(self.now), "name": "Twisted bow", "src": "Chambers of Xeric", "n": 1, "gp": 1_600_000_000}
        request = {"id": "batch-0001", "news": [drop], "seen": a["seen"], "live": True}
        self.assertEqual([], (await self.post("/api/sync", request, a["token"]))[1]["lines"], "not told about yourself")
        await self.post("/api/sync", request, a["token"])
        self.assertEqual([G], self.filed, "a repeat counts once")
        reply = (await self.post("/api/sync", {"seen": b["seen"]}, b["token"]))[1]
        self.assertEqual([{"kind": "moment", "text": "Crab Fan got Twisted bow from Chambers of Xeric (1.6B gp)!"}], reply["lines"])
        self.assertEqual([], (await self.post("/api/sync", {"seen": reply["seen"]}, b["token"]))[1]["lines"])
        await self.post("/api/sync", {**request, "id": "batch-0002"}, a["token"])
        self.assertEqual([], (await self.post("/api/sync", {"seen": reply["seen"]}, b["token"]))[1]["lines"], "not too often")

    async def test_moments_need_a_yes(self):
        a, b = (await self.join())[2][1], (await self.join("Mole Man", "other"))[2][1]
        pet = {"k": "pet", "at": int(self.now), "name": "Olmlet", "n": 1}
        await self.post("/api/sync", {"id": "batch-0001", "news": [pet]}, a["token"])
        self.assertEqual([], (await self.post("/api/sync", {"seen": 0}, b["token"]))[1]["lines"])

    async def test_leaving(self):
        token = (await self.join())[2][1]["token"]
        self.assertEqual(200, (await self.post("/api/leave", {}, token))[0])
        self.assertEqual(401, (await self.post("/api/sync", {}, token))[0])

    async def test_nonsense(self):
        for name in ("", None, 5, "<script>", "x" * 13, ["a"]):
            self.assertEqual(400, (await self.post("/api/join", {"character": name}))[0])
        token = (await self.join())[2][1]["token"]
        for data in ({"news": 5}, {"news": [None], "id": "batch-0001"}, {"seen": "x"}, {"seen": -1}, {"seen": True, "id": 7, "news": [1]}):
            self.assertEqual(200, (await self.post("/api/sync", data, token))[0], data)
        reply = await self.site.answer(Request("POST", "/api/sync", body=b"[1]", token=token), self.now)
        self.assertEqual(400, reply.status)
        self.assertEqual(413, (await self.site.answer(Request("POST", "/api/sync", body=b"x" * 70000, token=token), self.now)).status)

    async def test_limits(self):
        results = [(await self.post("/api/join", {"character": "Crab Fan"}, address="9"))[0] for _ in range(12)]
        self.assertEqual(2, results.count(429))

    async def test_secrets_are_not_kept(self):
        token = (await self.join())[2][1]["token"]
        self.assertNotIn(token, str([dict(r) for t in ("members", "joins") for r in self.store.db.execute(f"SELECT * FROM {t}")]))


if __name__ == "__main__":
    unittest.main()
