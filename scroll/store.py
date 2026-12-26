"""Everything the bot remembers, in one SQLite file."""
import hashlib
import json
import secrets
import sqlite3
import time

from .wire import same_name

SCHEMA = """
CREATE TABLE IF NOT EXISTS papers (
    guild INTEGER PRIMARY KEY, name TEXT NOT NULL, news_channel INTEGER NOT NULL,
    editor_channel INTEGER NOT NULL, event_channel INTEGER NOT NULL, editor_role INTEGER NOT NULL,
    day INTEGER NOT NULL, hour INTEGER NOT NULL, timezone TEXT NOT NULL, last_draft_day TEXT,
    boss TEXT NOT NULL, next_boss TEXT,
    poll_day INTEGER NOT NULL DEFAULT 0, event_day INTEGER NOT NULL DEFAULT 5, event_hour INTEGER NOT NULL DEFAULT 14,
    event_length INTEGER NOT NULL DEFAULT 24, world INTEGER NOT NULL DEFAULT 330, polls INTEGER NOT NULL DEFAULT 1,
    bot_bounties INTEGER NOT NULL DEFAULT 1, last_poll_day TEXT, last_bounty INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS members (
    id TEXT PRIMARY KEY, guild INTEGER NOT NULL, user INTEGER NOT NULL, rsn TEXT NOT NULL,
    rsn_key TEXT NOT NULL, token TEXT NOT NULL UNIQUE, live INTEGER NOT NULL DEFAULT 0, joined INTEGER NOT NULL,
    UNIQUE (guild, rsn_key));
CREATE TABLE IF NOT EXISTS joins (
    id TEXT PRIMARY KEY, secret TEXT NOT NULL UNIQUE, code TEXT NOT NULL, rsn TEXT NOT NULL, at INTEGER NOT NULL,
    browser TEXT, user INTEGER, guild INTEGER, token TEXT, choices TEXT);
CREATE TABLE IF NOT EXISTS news (
    id INTEGER PRIMARY KEY AUTOINCREMENT, guild INTEGER NOT NULL, member TEXT NOT NULL REFERENCES members ON DELETE CASCADE,
    kind TEXT NOT NULL, at INTEGER NOT NULL, name TEXT NOT NULL, source TEXT NOT NULL,
    amount INTEGER NOT NULL, value INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS tracked (
    member TEXT PRIMARY KEY REFERENCES members ON DELETE CASCADE, player INTEGER NOT NULL, totals TEXT NOT NULL,
    synced INTEGER NOT NULL, tried INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS introduced (member TEXT PRIMARY KEY REFERENCES members ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS batches (id TEXT PRIMARY KEY, at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS letters (
    id INTEGER PRIMARY KEY AUTOINCREMENT, guild INTEGER NOT NULL, user INTEGER NOT NULL, author TEXT NOT NULL,
    kind TEXT NOT NULL, text TEXT NOT NULL, at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS asks (
    message INTEGER PRIMARY KEY, guild INTEGER NOT NULL, user INTEGER NOT NULL, author TEXT NOT NULL,
    text TEXT NOT NULL, at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS notices (
    id INTEGER PRIMARY KEY AUTOINCREMENT, guild INTEGER NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL,
    at INTEGER NOT NULL, member TEXT REFERENCES members ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS reminded (guild INTEGER NOT NULL, what TEXT NOT NULL, at INTEGER NOT NULL, UNIQUE (guild, what));
CREATE TABLE IF NOT EXISTS ideas (
    guild INTEGER NOT NULL, user INTEGER NOT NULL, text TEXT NOT NULL, at INTEGER NOT NULL, UNIQUE (guild, user));
CREATE TABLE IF NOT EXISTS polls (
    id INTEGER PRIMARY KEY, guild INTEGER NOT NULL, message INTEGER NOT NULL, ends INTEGER NOT NULL,
    choices TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, guild INTEGER NOT NULL, title TEXT NOT NULL, kind TEXT NOT NULL,
    target TEXT NOT NULL, starts INTEGER NOT NULL, ends INTEGER NOT NULL, buy_in INTEGER NOT NULL DEFAULT 0,
    discord INTEGER, message INTEGER, state TEXT NOT NULL DEFAULT 'planned', people INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS pledges (
    id INTEGER PRIMARY KEY AUTOINCREMENT, guild INTEGER NOT NULL, event INTEGER NOT NULL REFERENCES events ON DELETE CASCADE,
    user INTEGER NOT NULL, name TEXT NOT NULL, amount INTEGER NOT NULL, kind TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'waiting', message INTEGER);
CREATE TABLE IF NOT EXISTS owed (
    id INTEGER PRIMARY KEY AUTOINCREMENT, guild INTEGER NOT NULL, who TEXT NOT NULL, what TEXT NOT NULL,
    reward TEXT NOT NULL, message INTEGER, paid INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS bounties (
    id INTEGER PRIMARY KEY AUTOINCREMENT, guild INTEGER NOT NULL, kind TEXT NOT NULL, target TEXT NOT NULL,
    amount INTEGER NOT NULL, reward TEXT NOT NULL, starts INTEGER NOT NULL, ends INTEGER NOT NULL,
    message INTEGER, winner TEXT, state TEXT NOT NULL DEFAULT 'open');
CREATE TABLE IF NOT EXISTS feats (
    id INTEGER PRIMARY KEY AUTOINCREMENT, guild INTEGER NOT NULL, title TEXT NOT NULL, who TEXT NOT NULL, text TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS claims (
    message INTEGER PRIMARY KEY, bounty INTEGER NOT NULL REFERENCES bounties ON DELETE CASCADE, user INTEGER NOT NULL,
    name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS issues (
    id INTEGER PRIMARY KEY, guild INTEGER NOT NULL, number INTEGER NOT NULL, published INTEGER,
    last_news INTEGER NOT NULL, last_letter INTEGER NOT NULL, message INTEGER, content TEXT NOT NULL);
"""
KEEP = 30 * 24 * 3600
JOIN_TIME = 10 * 60
MAX_JOINS = 500
LINKED = "linked:"  # Goes where a connection key would, for characters linked without the plugin


class NameTaken(Exception):
    pass


def fingerprint(secret):
    """Secrets are only stored like this, so a copy of the database can't be used to pose as a player."""
    return hashlib.sha256(secret.encode()).hexdigest()


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(SCHEMA)

    def _one(self, sql, *args):
        row = self.db.execute(sql, args).fetchone()
        return dict(row) if row else None

    def _all(self, sql, *args):
        return [dict(row) for row in self.db.execute(sql, args)]

    def _add(self, table, **values):
        """Table and column names only ever come from this code, never from a message."""
        return self.db.execute(f"INSERT INTO {table} ({', '.join(values)}) VALUES ({', '.join('?' * len(values))})",
                               tuple(values.values())).lastrowid

    # The paper itself

    def paper(self, guild):
        return self._one("SELECT * FROM papers WHERE guild = ?", guild)

    def papers(self):
        return self._all("SELECT * FROM papers")

    def save_paper(self, guild, **settings):
        """Creates a clan's paper, or changes only the settings given."""
        if self.paper(guild):
            self.db.execute(f"UPDATE papers SET {', '.join(f'{name} = ?' for name in settings)} WHERE guild = ?",
                            (*settings.values(), guild))
        else:
            self._add("papers", guild=guild, **settings)

    def drafted_on(self, guild, day):
        self.db.execute("UPDATE papers SET last_draft_day = ? WHERE guild = ?", (day, guild))

    def set_boss(self, guild, this_week=None, next_week=None):
        if this_week:
            self.db.execute("UPDATE papers SET boss = ? WHERE guild = ?", (this_week, guild))
        if next_week:
            self.db.execute("UPDATE papers SET next_boss = ? WHERE guild = ?", (next_week, guild))

    # Members

    def start_join(self, rsn, now=None):
        """A player pressed Join. Returns the request and the secret only their plugin knows."""
        now = int(now or time.time())
        self.db.execute("DELETE FROM joins WHERE at < ?", (now - JOIN_TIME,))
        if self._one("SELECT COUNT(*) AS n FROM joins")["n"] >= MAX_JOINS:
            return None
        secret = secrets.token_urlsafe(32)
        code = "".join(secrets.choice("ABCDEFGHJKMNPQRSTUVWXYZ23456789") for _ in range(4))
        join = {"id": secrets.token_urlsafe(16), "secret": fingerprint(secret), "code": code, "rsn": rsn, "at": now}
        self._add("joins", **join)
        return {**join, "secret": secret}

    def pending(self, join_id, now=None):
        return self._one("SELECT * FROM joins WHERE id = ? AND at >= ?", join_id, int(now or time.time()) - JOIN_TIME)

    def update_join(self, join_id, **values):
        self.db.execute(f"UPDATE joins SET {', '.join(f'{name} = ?' for name in values)} WHERE id = ?", (*values.values(), join_id))

    def approve_join(self, join_id, choices, now=None):
        """The player said yes in their browser. Adds the character, or gives its owner a fresh token."""
        join = self.pending(join_id, now)
        if not join or not join["user"] or join["token"]:
            return None
        token = secrets.token_urlsafe(32)
        existing = self._one("SELECT * FROM members WHERE guild = ? AND rsn_key = ?", join["guild"], same_name(join["rsn"]))
        if existing and existing["user"] != join["user"]:
            if not existing["token"].startswith(LINKED):
                raise NameTaken(join["rsn"])
            # Being logged in to the character proves more than typing its name did
            self.db.execute("DELETE FROM members WHERE id = ?", (existing["id"],))
            existing = None
        if existing:
            self.db.execute("UPDATE members SET token = ?, rsn = ? WHERE id = ?", (fingerprint(token), join["rsn"], existing["id"]))
            member = existing["id"]
        else:
            member = secrets.token_urlsafe(9)
            self._add("members", id=member, guild=join["guild"], user=join["user"], rsn=join["rsn"],
                      rsn_key=same_name(join["rsn"]), token=fingerprint(token), joined=int(now or time.time()))
        self.update_join(join_id, token=token, choices=json.dumps(choices))
        return self.member(member)

    def finish_join(self, secret, now=None):
        """The plugin asks whether it is done. Returns (state, join). The token is handed over once, then forgotten here."""
        join = self._one("SELECT * FROM joins WHERE secret = ? AND at >= ?", fingerprint(secret), int(now or time.time()) - JOIN_TIME)
        if not join:
            return "expired", None
        if not join["token"]:
            return "waiting", None
        self.db.execute("DELETE FROM joins WHERE id = ?", (join["id"],))
        return "joined", {**join, "choices": json.loads(join["choices"])}

    def link(self, guild, user, rsn, player, totals, now):
        """Adds a character by name, for Wise Old Man. Returns its id."""
        existing = self._one("SELECT * FROM members WHERE guild = ? AND rsn_key = ?", guild, same_name(rsn))
        if existing and existing["user"] != user:
            raise NameTaken(rsn)
        member = existing["id"] if existing else secrets.token_urlsafe(9)
        if not existing:
            self._add("members", id=member, guild=guild, user=user, rsn=rsn, rsn_key=same_name(rsn),
                      token=LINKED + secrets.token_hex(32), joined=now)
        self.db.execute("INSERT OR IGNORE INTO tracked VALUES (?, ?, ?, ?, 0)", (member, player, json.dumps(totals), now))
        return member

    def links(self, guild):
        rows = self._all("SELECT tracked.*, members.rsn, members.guild, members.user FROM tracked"
                         " JOIN members ON members.id = tracked.member WHERE members.guild = ?", guild)
        return [{**row, "totals": json.loads(row["totals"])} for row in rows]

    def not_introduced(self, guild):
        done = {row["member"] for row in self._all("SELECT member FROM introduced")}
        found = [link for link in self.links(guild) if link["member"] not in done]
        return sorted(found, key=lambda link: (self.member(link["member"])["joined"], link["rsn"].lower()))

    def tracking(self, member):
        row = self._one("SELECT tracked.*, members.rsn, members.guild, members.user FROM tracked"
                        " JOIN members ON members.id = tracked.member WHERE tracked.member = ?", member)
        return {**row, "totals": json.loads(row["totals"])} if row else None

    def is_linked(self, guild, rsn):
        return bool(self._one("SELECT 1 FROM tracked JOIN members ON members.id = tracked.member"
                              " WHERE members.guild = ? AND members.rsn_key = ?", guild, same_name(rsn)))

    def tracked(self, member, player, totals, news, now):
        """Files news from Wise Old Man and moves the totals along, both or neither."""
        guild = self.member(member)["guild"]
        self.db.execute("BEGIN IMMEDIATE")
        try:
            self.db.executemany(
                "INSERT INTO news (guild, member, kind, at, name, source, amount, value) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [(guild, member, n.kind, n.at, n.name, n.source, n.amount, n.value) for n in news])
            self.db.execute("UPDATE tracked SET player = ?, totals = ?, synced = ? WHERE member = ?",
                            (player, json.dumps(totals), now, member))
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def tried(self, member, now):
        self.db.execute("UPDATE tracked SET tried = ? WHERE member = ?", (now, member))

    def kinds_from_plugin(self, member, tracker):
        """What a member's plugin has shared lately."""
        return {row["kind"] for row in self._all("SELECT DISTINCT kind FROM news WHERE member = ? AND source != ?", member, tracker)}

    def contests(self, guild, start, end):
        """Events and bounties that were open at some point between two times."""
        return [{"starts": row["starts"], "ends": row["ends"], "event": row["event"]} for row in self._all(
            "SELECT starts, ends, 1 AS event FROM events WHERE guild = ? AND kind != 'other' AND state != 'cancelled'"
            " AND starts <= ? AND ends >= ? UNION ALL SELECT starts, ends, 0 FROM bounties WHERE guild = ? AND kind != 'other'"
            " AND state = 'open' AND starts <= ? AND ends >= ?", guild, end, start, guild, end, start)]

    def by_token(self, token):
        return self._one("SELECT * FROM members WHERE token = ?", fingerprint(token))

    def set_live(self, member_id, live):
        self.db.execute("UPDATE members SET live = ? WHERE id = ?", (int(live), member_id))

    def member(self, member_id):
        return self._one("SELECT * FROM members WHERE id = ?", member_id)

    def characters(self, guild, user):
        return self._all("SELECT * FROM members WHERE guild = ? AND user = ? ORDER BY joined", guild, user)

    def leave(self, guild, user):
        """Forgets a player completely: their codes, unpublished news and letters."""
        names = [member["rsn"] for member in self.characters(guild, user)]
        for name in names:
            self.db.execute("DELETE FROM feats WHERE guild = ? AND who = ?", (guild, name))
        self.db.execute("DELETE FROM members WHERE guild = ? AND user = ?", (guild, user))
        self.db.execute("DELETE FROM letters WHERE guild = ? AND user = ?", (guild, user))
        self.db.execute("DELETE FROM asks WHERE guild = ? AND user = ?", (guild, user))
        self.db.execute("DELETE FROM ideas WHERE guild = ? AND user = ?", (guild, user))
        # A draft may already mention them, so it has to be written again
        self.db.execute("DELETE FROM issues WHERE guild = ? AND published IS NULL", (guild,))
        return names

    def remove_character(self, guild, rsn):
        member = self._one("SELECT * FROM members WHERE guild = ? AND rsn_key = ?", guild, same_name(rsn))
        if member:
            self.db.execute("DELETE FROM members WHERE id = ?", (member["id"],))
            self.db.execute("DELETE FROM issues WHERE guild = ? AND published IS NULL", (guild,))
        return bool(member)

    # News

    def add_batch(self, guild, batch, now=None):
        """Returns False if this batch was already filed."""
        now = int(now or time.time())
        self.db.execute("BEGIN IMMEDIATE")
        try:
            new = self.db.execute("INSERT OR IGNORE INTO batches VALUES (?, ?)", (batch.id, now)).rowcount == 1
            if new:
                self.db.executemany(
                    "INSERT INTO news (guild, member, kind, at, name, source, amount, value)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    [(guild, batch.member_id, n.kind, n.at, n.name, n.source, n.amount, n.value) for n in batch.news])
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        return new

    def fresh_news(self, guild, since):
        """News no issue has covered yet, however late it arrived, leaving out anything older than since."""
        covered = self._one("SELECT MAX(last_news) AS id FROM issues WHERE guild = ? AND published IS NOT NULL", guild)
        return self._all(
            "SELECT news.*, members.rsn FROM news JOIN members ON members.id = news.member"
            " WHERE news.guild = ? AND news.id > ? AND news.at > ? ORDER BY news.at, news.id",
            guild, covered["id"] or 0, since)

    def news_between(self, guild, start, end):
        """News in the order it arrived."""
        return self._all(
            "SELECT news.*, members.rsn, members.user FROM news JOIN members ON members.id = news.member"
            " WHERE news.guild = ? AND news.at >= ? AND news.at <= ? ORDER BY news.id", guild, start, end)

    def news_about(self, guild, user):
        return self._all(
            "SELECT news.kind, COUNT(*) AS count FROM news JOIN members ON members.id = news.member"
            " WHERE news.guild = ? AND members.user = ? GROUP BY news.kind ORDER BY news.kind", guild, user)

    def add_letter(self, guild, user, author, kind, text, now=None):
        self.db.execute("INSERT INTO letters (guild, user, author, kind, text, at) VALUES (?, ?, ?, ?, ?, ?)",
                        (guild, user, author, kind, text, int(now or time.time())))

    def letters(self, guild, limit):
        """The oldest letters first. Any over the limit wait for the next issue."""
        return self._all("SELECT * FROM letters WHERE guild = ? ORDER BY id LIMIT ?", guild, limit)

    def letters_waiting(self, guild, user):
        return self._one("SELECT COUNT(*) AS n FROM letters WHERE guild = ? AND user = ?", guild, user)["n"]

    # Lines for the game chat box

    def notice(self, guild, kind, text, member=None, now=None):
        self._add("notices", guild=guild, kind=kind, text=text, at=int(now or time.time()), member=member)

    def notices(self, guild, seen, since, not_from):
        return self._all(
            "SELECT id, kind, text FROM notices WHERE guild = ? AND id > ? AND at >= ? AND (member IS NULL OR member != ?)"
            " ORDER BY id DESC LIMIT 5", guild, seen, since, not_from)[::-1]

    def last_notice(self, guild):
        return self._one("SELECT MAX(id) AS id FROM notices WHERE guild = ?", guild)["id"] or 0

    def first_time(self, guild, what, now=None):
        """True once for each thing, so nothing is announced twice, even after a restart."""
        return self.db.execute("INSERT OR IGNORE INTO reminded VALUES (?, ?, ?)",
                               (guild, what, int(now or time.time()))).rowcount == 1

    # Ideas, polls and events

    def idea(self, guild, user, text, now=None):
        """Each member has one idea waiting. A new one replaces it."""
        self.db.execute("INSERT OR REPLACE INTO ideas VALUES (?, ?, ?, ?)", (guild, user, text, int(now or time.time())))

    def ideas(self, guild):
        return self._all("SELECT MIN(text) AS text, COUNT(*) AS votes FROM ideas WHERE guild = ?"
                         " GROUP BY LOWER(text) ORDER BY votes DESC, MIN(at)", guild)

    def clear_ideas(self, guild, texts):
        for text in texts:
            self.db.execute("DELETE FROM ideas WHERE guild = ? AND LOWER(text) = LOWER(?)", (guild, text))

    def add(self, table, **values):
        """For events, polls, pledges, bounties, claims and owed."""
        return self._add(table, **values)

    def change(self, table, row_id, **values):
        self.db.execute(f"UPDATE {table} SET {', '.join(f'{name} = ?' for name in values)} WHERE id = ?", (*values.values(), row_id))

    def move(self, table, row_id, before, after):
        """Changes state only if nobody else already has. Returns whether it did."""
        return self.db.execute(f"UPDATE {table} SET state = ? WHERE id = ? AND state = ?", (after, row_id, before)).rowcount == 1

    def get(self, table, **where):
        rows = self.find(table, **where)
        return rows[-1] if rows else None

    def find(self, table, **where):
        order = "message" if table == "claims" else "id"
        return self._all(f"SELECT * FROM {table} WHERE {' AND '.join(f'{name} = ?' for name in where)} ORDER BY {order}", *where.values())

    def pool(self, event):
        """What staff have actually received for an event."""
        return self._one("SELECT COALESCE(SUM(amount), 0) AS n FROM pledges WHERE event = ? AND state = 'received'", event)["n"]

    # Quotes waiting for the person who said them to agree

    def ask(self, message, guild, user, author, text, now=None):
        self.db.execute("INSERT INTO asks VALUES (?, ?, ?, ?, ?, ?)", (message, guild, user, author, text, int(now or time.time())))

    def asked(self, message):
        return self._one("SELECT * FROM asks WHERE message = ?", message)

    def being_asked(self, guild, user):
        return self._one("SELECT COUNT(*) AS n FROM asks WHERE guild = ? AND user = ?", guild, user)["n"] > 0

    def answer(self, message, yes):
        """Returns False if there was nothing left to answer."""
        ask = self.asked(message)
        done = bool(ask) and self.db.execute("DELETE FROM asks WHERE message = ?", (message,)).rowcount == 1
        if done and yes:
            self.add_letter(ask["guild"], ask["user"], ask["author"], "quote", ask["text"])
        return done

    # Issues

    def save_draft(self, guild, issue, news, letters):
        """Replaces any unpublished draft. news and letters are the ones it covers."""
        self.db.execute("DELETE FROM issues WHERE guild = ? AND published IS NULL", (guild,))
        before = self._one("SELECT MAX(last_news) AS id FROM issues WHERE guild = ?", guild)["id"] or 0
        self.db.execute(
            "INSERT INTO issues (guild, number, last_news, last_letter, content) VALUES (?, ?, ?, ?, ?)",
            (guild, issue["number"], max([before] + [n["id"] for n in news]), max([0] + [l["id"] for l in letters]),
             json.dumps(issue)))

    def next_number(self, guild):
        row = self._one("SELECT MAX(number) AS n FROM issues WHERE guild = ? AND published IS NOT NULL", guild)
        return (row["n"] or 0) + 1

    def draft(self, guild):
        row = self._one("SELECT * FROM issues WHERE guild = ? AND published IS NULL", guild)
        if row:
            row["content"] = json.loads(row["content"])
        return row

    def update_draft(self, draft_id, issue=None, message=None):
        if issue is not None:
            self.db.execute("UPDATE issues SET content = ? WHERE id = ?", (json.dumps(issue), draft_id))
        if message is not None:
            self.db.execute("UPDATE issues SET message = ? WHERE id = ?", (message, draft_id))

    def publish(self, draft, now=None):
        """Marks a draft as published, starts the next boss, clears printed letters and tidies up old news."""
        now = int(now or time.time())
        done = self.db.execute("UPDATE issues SET published = ? WHERE id = ? AND published IS NULL",
                               (now, draft["id"])).rowcount
        if done:
            self.db.execute("DELETE FROM feats WHERE guild = ? AND id <= ?", (draft["guild"], draft["content"].get("last_feat", 0)))
            for member in draft["content"].get("introduces", []):
                if self.member(member):
                    self.db.execute("INSERT OR IGNORE INTO introduced VALUES (?)", (member,))
            self.db.execute("UPDATE papers SET boss = ?, next_boss = NULL WHERE guild = ?",
                            (draft["content"]["next_boss"], draft["guild"]))
            self.db.execute("DELETE FROM letters WHERE guild = ? AND id <= ?", (draft["guild"], draft["last_letter"]))
            self.db.execute("DELETE FROM news WHERE at < ?", (now - KEEP,))
            self.db.execute("DELETE FROM asks WHERE at < ?", (now - KEEP // 2,))
            self.db.execute("DELETE FROM notices WHERE at < ?", (now - KEEP // 15,))
            self.db.execute("DELETE FROM reminded WHERE at < ?", (now - 2 * KEEP,))
            self.db.execute("DELETE FROM batches WHERE at < ?", (now - KEEP,))
        return bool(done)
