"""Runs the clan's week in Discord: polls, events, reminders, bounties and prize pools."""
import asyncio
import datetime
import json
import logging
import time
from typing import Optional
from zoneinfo import ZoneInfo

import discord
from discord import app_commands

from . import bosses, clan, wire
from .clan import DAYS
from .clan_details import CLAN, COMMAND
from .newsroom import money

log = logging.getLogger("scroll.organiser")
POLL_HOUR = 12
POLL_TIME = 48 * 3600
LOOK_BACK = 14 * 24 * 3600
WAIT_FOR_NEWS = 15 * 60  # So the last kills of an event have time to arrive
MAX_OPEN = 10
AMOUNTS = (500_000, 1_000_000, 5_000_000)
SKILL_ONLY = ("Buy-ins are only for events decided by effort, like most kills or most XP. Jagex doesn't allow games of chance, "
              "so anything down to luck has to be free to enter.")


def safe(text):
    return discord.utils.escape_markdown(str(text))


async def say(interaction, text, **extra):
    """Replies so that only the person who asked can see it."""
    if interaction.response.is_done():
        await interaction.followup.send(text, ephemeral=True, **extra)
    else:
        await interaction.response.send_message(text, ephemeral=True, **extra)


class Organiser:
    def __init__(self, bot):
        self.bot, self.store = bot, bot.store
        self.lock = asyncio.Lock()

    def views(self):
        return [EventView(self), PledgeView(self), ClaimView(self), DecideView(self), PaidView(self)]

    def channel(self, paper, which):
        channel = self.bot.get_channel(paper[which])
        if channel is None:
            log.warning(f"A channel for %s is missing. Run /{COMMAND} setup again.", paper["name"])
        return channel

    # The clock

    async def tick(self, paper, now=None):
        """Runs every minute. One part going wrong never stops the others."""
        now = int(now or time.time())
        async with self.lock:
            for job in (self.open_poll, self.close_polls, self.remind, self.run_events, self.tidy_bounties, self.post_bot_bounty):
                try:
                    await job(paper, now)
                except Exception:
                    log.exception("%s went wrong for %s", job.__name__, paper["name"])

    def local(self, paper, now):
        return datetime.datetime.fromtimestamp(now, ZoneInfo(paper["timezone"]))

    # Polls

    async def open_poll(self, paper, now):
        today, guild = self.local(paper, now), paper["guild"]
        day = today.date().isoformat()
        if not paper["polls"] or today.weekday() != paper["poll_day"] or today.hour < POLL_HOUR or paper["last_poll_day"] == day:
            return
        self.store.save_paper(guild, last_poll_day=day)
        if self.store.find("polls", guild=guild, done=0) or not (channel := self.channel(paper, "event_channel")):
            return
        past = [e for e in self.store.find("events", guild=guild, state="done")][::-1]
        found = clan.choices(self.store.news_between(guild, now - LOOK_BACK, now), past, self.store.ideas(guild), f"{guild}/{day}")
        poll = discord.Poll(question="What should we do this week?", duration=datetime.timedelta(seconds=POLL_TIME))
        for choice in found:
            poll.add_answer(text=choice["title"])
        reasons = "\n".join(f"- {safe(c['title'])}: {c['why']}" for c in found)
        message = await channel.send(f"**Pick the next clan event!** Voting closes <t:{now + POLL_TIME}:R>.\n{reasons}\n"
                                     f"Got a better idea? Use /{COMMAND} suggest for next time.", poll=poll)
        self.store.add("polls", guild=guild, message=message.id, ends=now + POLL_TIME, choices=json.dumps(found))
        self.store.clear_ideas(guild, [i["text"] for i in self.store.ideas(guild)[:3]])
        self.store.notice(guild, "event", "Vote for the next clan event in Discord!", now=now)

    async def close_polls(self, paper, now):
        for poll in self.store.find("polls", guild=paper["guild"], done=0):
            # Discord takes a moment to count the last votes
            if now < poll["ends"] + 120:
                continue
            self.store.change("polls", poll["id"], done=1)
            channel = self.channel(paper, "event_channel")
            try:
                message = await channel.fetch_message(poll["message"]) if channel else None
            except discord.NotFound:
                message = None
            if message is None or message.poll is None:
                continue
            votes = [answer.vote_count for answer in message.poll.answers]
            if not any(votes):
                await channel.send(f"Nobody voted this week, so there's no event. Staff can still run one with /{COMMAND} event new.")
                continue
            choice = json.loads(poll["choices"])[votes.index(max(votes))]
            start = clan.next_time(self.local(paper, now + 12 * 3600), paper["event_day"], paper["event_hour"])
            await self.create(paper, choice["title"], choice["kind"], choice["target"], int(start.timestamp()), paper["event_length"], 0,
                              f"You picked it, with {max(votes)} vote{'s' * (max(votes) != 1)}!")

    # Events

    async def create(self, paper, title, kind, target, starts, hours, buy_in, intro):
        """Makes the Discord event and announces it."""
        guild, channel = self.bot.get_guild(paper["guild"]), self.channel(paper, "event_channel")
        ends = starts + hours * 3600
        how = {"kills": f"Whoever gets the most {target} kills wins.", "xp": f"Whoever earns the most {target} XP wins."}.get(kind, "")
        if how:
            how += (f" It's counted for you if you share it in Clan Clubhouse or use /{COMMAND} link. If you linked, log out just "
                    "before the start and right after the end, because the hiscores only update when you log out.")
        made = await guild.create_scheduled_event(
            name=title[:100], description=how or f"A {CLAN} event.", start_time=datetime.datetime.fromtimestamp(starts, datetime.UTC),
            end_time=datetime.datetime.fromtimestamp(ends, datetime.UTC), entity_type=discord.EntityType.external,
            privacy_level=discord.PrivacyLevel.guild_only, location=f"World {paper['world']}")
        event = self.store.add("events", guild=paper["guild"], title=title, kind=kind, target=target, starts=starts, ends=ends,
                               buy_in=buy_in, discord=made.id)
        event = self.store.get("events", id=event)
        message = await channel.send(f"{intro}\n{self.describe(event)}\n{made.url}", view=EventView(self, event))
        self.store.change("events", event["id"], message=message.id)
        self.store.notice(paper["guild"], "event", f"New clan event: {title}. Sign up in Discord!")
        return event

    def describe(self, event):
        pool = self.store.pool(event["id"])
        lines = [f"## {safe(event['title'])}", f"<t:{event['starts']}:F> (<t:{event['starts']}:R>)", f"**Prize pool:** {money(pool)}"]
        if event["buy_in"]:
            lines.append(f"**Buy-in:** {money(event['buy_in'])} for a share of the prizes. Anyone can still play for fun.")
        return "\n".join(lines)

    async def refresh(self, event):
        paper = self.store.paper(event["guild"])
        channel = self.channel(paper, "event_channel")
        if channel and event["message"]:
            link = f"https://discord.com/events/{event['guild']}/{event['discord']}"
            await channel.get_partial_message(event["message"]).edit(content=f"{self.describe(event)}\n{link}", view=EventView(self, event))

    async def remind(self, paper, now):
        """Reminds about every Discord event, including ones staff made by hand."""
        guild, channel = self.bot.get_guild(paper["guild"]), self.channel(paper, "event_channel")
        for event in guild.scheduled_events if guild else []:
            starts = int(event.start_time.timestamp())
            left = starts - now
            if event.status in (discord.EventStatus.completed, discord.EventStatus.cancelled) or not -600 <= left <= 3600:
                continue
            step = 0 if left <= 0 else 15 if left <= 900 else 60
            if not self.store.first_time(guild.id, f"{event.id}/{starts}/{step}", now):
                continue
            minutes = max(1, round(left / 60))
            soon = "has started" if step == 0 else f"starts in {minutes} minute{'s' * (minutes != 1)}"
            place = wire.plain(event.location or "", 40)
            self.store.notice(guild.id, "event", f"{wire.plain(event.name)} {soon}{f' ({place})' if place else ''}.", now=now)
            if channel and step != 15:
                await channel.send(f"**{safe(event.name)}** {soon}{f' on {safe(place)}' if place else ''}! {event.url}")

    async def run_events(self, paper, now):
        guild = self.bot.get_guild(paper["guild"])
        for state in ("planned", "running"):
            for event in self.store.find("events", guild=paper["guild"], state=state):
                live = guild.get_scheduled_event(event["discord"]) if guild else None
                if live is None and guild and now < event["starts"]:
                    try:
                        live = await guild.fetch_scheduled_event(event["discord"])
                    except discord.NotFound:
                        # Someone deleted it in Discord
                        await self.cancel(paper, event)
                        continue
                if live and live.status == discord.EventStatus.cancelled:
                    await self.cancel(paper, event)
                    continue
                if live and live.end_time:
                    # Staff can move an event in Discord and everything follows
                    times = int(live.start_time.timestamp()), int(live.end_time.timestamp())
                    if times != (event["starts"], event["ends"]):
                        self.store.change("events", event["id"], starts=times[0], ends=times[1])
                        event.update(starts=times[0], ends=times[1])
                if state == "planned" and now >= event["starts"]:
                    self.store.move("events", event["id"], "planned", "running")
                elif state == "running" and now >= event["ends"] + WAIT_FOR_NEWS and self.store.move("events", event["id"], "running", "done"):
                    await self.finish(paper, event)

    async def cancel(self, paper, event):
        if not (self.store.move("events", event["id"], "planned", "cancelled") or self.store.move("events", event["id"], "running", "cancelled")):
            return
        paid = [p for p in self.store.find("pledges", event=event["id"], state="received")]
        desk, channel = self.channel(paper, "editor_channel"), self.channel(paper, "event_channel")
        if channel:
            await channel.send(f"**{safe(event['title'])}** has been cancelled.")
        if paid and desk:
            await desk.send(f"**{safe(event['title'])}** was cancelled. Please return:\n" + "\n".join(
                f"- {money(p['amount'])} to {safe(p['name'])}" for p in paid)[:1800])

    async def finish(self, paper, event):
        """Works out the scores and prizes, and tells everyone."""
        channel, desk, guild = self.channel(paper, "event_channel"), self.channel(paper, "editor_channel"), paper["guild"]
        news = self.store.news_between(guild, event["starts"], event["ends"])
        ranking, pool = clan.scores(news, event["kind"], event["target"]), self.store.pool(event["id"])
        self.store.change("events", event["id"], people=len(ranking))
        name = safe(event["title"])
        if event["kind"] == "other":
            if desk:
                await desk.send(f"**{name}** is over. I can't score this one, so please pick the winners. Prize pool: {money(pool)}.")
            if channel:
                await channel.send(f"**{name}** is over. Thanks for coming! Staff will announce the results.")
            return
        if not ranking:
            if channel:
                await channel.send(f"**{name}** is over, but nobody shared any results.")
            if pool and desk:
                await desk.send(f"Nobody scored in **{name}**. Please return the {money(pool)} prize pool.")
            return
        owners = {n["rsn"]: n["user"] for n in news}
        paid = {p["user"] for p in self.store.find("pledges", event=event["id"], state="received", kind="buyin")}
        players = [who for who, _ in ranking if not event["buy_in"] or owners[who] in paid]
        prizes = clan.split(pool, players)
        unit = "XP" if event["kind"] == "xp" else "kills"
        won = dict(prizes)
        lines = [f"{i}. **{safe(who)}**: {n:,} {unit}" + (f", wins {money(won[who])}" if who in won else "") for i, (who, n) in enumerate(ranking[:10], 1)]
        if len(ranking) > 10:
            lines.append(f"...and {len(ranking) - 10} more took part. Well played!")
        if channel:
            await channel.send(f"## {name}: results\n" + "\n".join(lines))
        first, best = ranking[0]
        self.store.notice(guild, "event", f"{first} won {event['title']} with {best:,} {unit}!")
        self.store.add("feats", guild=guild, title="Champion of the Clan", who=first, text=f"Won {event['title']} with {best:,}.")
        for who, prize in prizes:
            await self.owe(paper, who, event["title"], money(prize))
        if pool and not prizes and desk:
            await desk.send(f"Nobody who paid the buy-in scored in **{name}**. Please return the {money(pool)} prize pool.")

    def coming_up(self, guild):
        lines = []
        events = [e for state in ("running", "planned") for e in self.store.find("events", guild=guild, state=state)]
        if events:
            lines += ["### Events"] + [f"- {safe(e['title'])}, " + (f"ends <t:{e['ends']}:R>" if e["state"] == "running" else f"<t:{e['starts']}:R>") for e in events]
        open_ones = self.store.find("bounties", guild=guild, state="open")
        if open_ones:
            lines += ["### Bounties"] + [f"- {safe(clan.bounty_text(b))}, for {safe(b['reward'])}. Ends <t:{b['ends']}:R>" for b in open_ones]
        return lines

    # Prize pools. Only what staff say they have received is counted. The bot never holds any gp.

    def next_event(self, guild):
        coming = [e for state in ("running", "planned") for e in self.store.find("events", guild=guild, state=state)]
        return min(coming, key=lambda e: e["starts"], default=None)

    async def donate(self, interaction, text):
        event = self.next_event(interaction.guild_id)
        if event is None:
            await say(interaction, "There's no event to donate to right now.")
            return
        await self.pledge(interaction, event, clan.gp(text), "donation")

    async def pledge(self, interaction, event, amount, kind):
        if amount is None:
            await say(interaction, "Please give an amount like 500k, 2m or 1500000.")
            return
        waiting = [p for p in self.store.find("pledges", event=event["id"], user=interaction.user.id) if p["state"] != "refused"]
        if kind == "buyin" and any(p["kind"] == "buyin" for p in waiting):
            await say(interaction, "You've already entered this one.")
            return
        if sum(p["state"] == "waiting" for p in waiting) >= 3:
            await say(interaction, "You have a few waiting already. Please hand those over first.")
            return
        await interaction.response.defer(ephemeral=True)
        paper = self.store.paper(event["guild"])
        desk, name = self.channel(paper, "editor_channel"), interaction.user.display_name
        what = "buy-in" if kind == "buyin" else "donation"
        message = await desk.send(f"{interaction.user.mention} offered a **{money(amount)}** {what} for **{safe(event['title'])}**.\n"
                                  "Press Received once you have the gp in game.", view=PledgeView(self))
        self.store.add("pledges", guild=event["guild"], event=event["id"], user=interaction.user.id, name=name, amount=amount, kind=kind, message=message.id)
        await say(interaction, f"Thank you! Please trade {money(amount)} to a staff member in game. It counts once they confirm it.")

    async def owe(self, paper, who, what, reward):
        desk = self.channel(paper, "editor_channel")
        if desk:
            message = await desk.send(f"**Owed:** {safe(reward)} to **{safe(who)}** for {safe(what)}.", view=PaidView(self))
            self.store.add("owed", guild=paper["guild"], who=who, what=what, reward=reward, message=message.id)

    # Bounties

    async def post_bounty(self, paper, kind, target, amount, reward, days, intro="**New bounty!**", now=None):
        now = int(now or time.time())
        row = self.store.add("bounties", guild=paper["guild"], kind=kind, target=target, amount=amount, reward=reward, starts=now,
                             ends=now + days * 24 * 3600)
        bounty = self.store.get("bounties", id=row)
        channel, text = self.channel(paper, "event_channel"), clan.bounty_text(bounty)
        how = ("Press Claim when you've done it, and staff will check." if kind == "other"
               else "First to do it wins. Clan Clubhouse spots it by itself if you share it.")
        message = await channel.send(f"{intro}\n## {safe(text)}\n**Reward:** {safe(reward)}\n{how} Ends <t:{bounty['ends']}:R>.",
                                     view=ClaimView(self) if kind == "other" else None)
        self.store.change("bounties", row, message=message.id)
        self.store.notice(paper["guild"], "bounty", f"New bounty: {text}. Reward: {reward}.", now=now)

    async def check_bounties(self, guild):
        """Called whenever news arrives."""
        paper = self.store.paper(guild)
        for bounty in self.store.find("bounties", guild=guild, state="open"):
            if bounty["kind"] != "other":
                who = clan.winner(self.store.news_between(guild, bounty["starts"], bounty["ends"]), bounty)
                if who:
                    await self.win(paper, bounty, who)

    async def win(self, paper, bounty, who):
        if not self.store.move("bounties", bounty["id"], "open", "won"):
            return False
        self.store.change("bounties", bounty["id"], winner=who)
        text, channel = clan.bounty_text(bounty), self.channel(paper, "event_channel")
        self.store.notice(paper["guild"], "bounty", f"{who} claimed a bounty: {text}!")
        self.store.add("feats", guild=paper["guild"], title="Bounty Hunter", who=who, text=f"{text}.")
        if channel:
            await self.close_message(channel, bounty, f"Claimed by **{safe(who)}**!")
            await channel.send(f"**{safe(who)}** claimed a bounty: {safe(text)}! Reward: {safe(bounty['reward'])}.")
        if bounty["reward"] != BOT_REWARD:
            await self.owe(paper, who, text, bounty["reward"])
        return True

    async def close_message(self, channel, bounty, ending):
        try:
            await channel.get_partial_message(bounty["message"]).edit(content=f"~~{safe(clan.bounty_text(bounty))}~~\n{ending}", view=None)
        except discord.HTTPException:
            pass

    async def tidy_bounties(self, paper, now):
        for bounty in self.store.find("bounties", guild=paper["guild"], state="open"):
            if now > bounty["ends"] + WAIT_FOR_NEWS and self.store.move("bounties", bounty["id"], "open", "ended"):
                if channel := self.channel(paper, "event_channel"):
                    await self.close_message(channel, bounty, "Time ran out on this one.")

    async def post_bot_bounty(self, paper, now):
        """A small weekly bounty for fun, in the middle of the day."""
        if not paper["bot_bounties"] or now < paper["last_bounty"] + 7 * 24 * 3600 or not POLL_HOUR <= self.local(paper, now).hour < 20:
            return
        self.store.save_paper(paper["guild"], last_bounty=now)
        found = clan.bot_bounty(self.store.news_between(paper["guild"], now - LOOK_BACK, now), paper["boss"])
        await self.post_bounty(paper, found["kind"], found["target"], found["amount"], BOT_REWARD, 7, "**The scribe's weekly bounty!**", now)


BOT_REWARD = "Your name in the scroll"


class DonateForm(discord.ui.Modal, title="Donate to the prize pool"):
    def __init__(self, organiser, event):
        super().__init__()
        self.organiser, self.event = organiser, event
        self.amount = discord.ui.TextInput(label="How much?", placeholder="Like 500k, 2m or 1500000", max_length=20)
        self.add_item(self.amount)

    async def on_submit(self, interaction):
        await self.organiser.pledge(interaction, self.event, clan.gp(self.amount.value), "donation")


class EventView(discord.ui.View):
    """Donations and entries, under an event's announcement. Like every view here, it keeps working after a restart."""

    def __init__(self, organiser, event=None):
        super().__init__(timeout=None)
        self.organiser = organiser
        if event and not event["buy_in"]:
            self.remove_item(self.enter)

    async def event(self, interaction):
        event = self.organiser.store.get("events", message=interaction.message.id)
        if event is None or event["state"] not in ("planned", "running"):
            await say(interaction, "This event is over.")
            return None
        return event

    async def give(self, interaction, amount):
        if event := await self.event(interaction):
            await self.organiser.pledge(interaction, event, amount, "donation")

    @discord.ui.button(label="Enter with buy-in", style=discord.ButtonStyle.success, custom_id="event:enter")
    async def enter(self, interaction, button):
        event = await self.event(interaction)
        if event and event["state"] != "planned":
            await say(interaction, "Entries have closed, but you can still play for fun.")
        elif event:
            await self.organiser.pledge(interaction, event, event["buy_in"], "buyin")

    @discord.ui.button(label="Donate 500K", style=discord.ButtonStyle.secondary, custom_id="event:give:0")
    async def small(self, interaction, button):
        await self.give(interaction, AMOUNTS[0])

    @discord.ui.button(label="1M", style=discord.ButtonStyle.secondary, custom_id="event:give:1")
    async def medium(self, interaction, button):
        await self.give(interaction, AMOUNTS[1])

    @discord.ui.button(label="5M", style=discord.ButtonStyle.secondary, custom_id="event:give:2")
    async def large(self, interaction, button):
        await self.give(interaction, AMOUNTS[2])

    @discord.ui.button(label="Other amount", style=discord.ButtonStyle.secondary, custom_id="event:give:other")
    async def other(self, interaction, button):
        if event := await self.event(interaction):
            await interaction.response.send_modal(DonateForm(self.organiser, event))


class StaffView(discord.ui.View):
    """Buttons only editors can press."""

    def __init__(self, organiser):
        super().__init__(timeout=None)
        self.organiser, self.store = organiser, organiser.store

    async def interaction_check(self, interaction):
        if self.organiser.bot.is_editor(interaction):
            return True
        await say(interaction, "Only the clan's editors can do that.")
        return False


class PledgeView(StaffView):
    async def settle(self, interaction, state, note):
        pledge = self.store.get("pledges", message=interaction.message.id)
        if pledge is None or not self.store.move("pledges", pledge["id"], "waiting", state):
            await say(interaction, "That's already been dealt with.")
            return
        event = self.store.get("events", id=pledge["event"])
        await interaction.response.edit_message(
            content=f"{note} {money(pledge['amount'])} from {safe(pledge['name'])} for **{safe(event['title'])}** ({interaction.user.mention}).", view=None)
        if state == "received":
            await self.organiser.refresh(event)

    @discord.ui.button(label="Received", style=discord.ButtonStyle.success, custom_id="pledge:yes")
    async def yes(self, interaction, button):
        await self.settle(interaction, "received", "Received")

    @discord.ui.button(label="Didn't happen", style=discord.ButtonStyle.secondary, custom_id="pledge:no")
    async def no(self, interaction, button):
        await self.settle(interaction, "refused", "Didn't receive")


class PaidView(StaffView):
    @discord.ui.button(label="Mark as paid", style=discord.ButtonStyle.success, custom_id="owed:paid")
    async def paid(self, interaction, button):
        owed = self.store.get("owed", message=interaction.message.id)
        if owed is None or owed["paid"]:
            await say(interaction, "That's already been paid.")
            return
        self.store.change("owed", owed["id"], paid=1)
        await interaction.response.edit_message(
            content=f"Paid {safe(owed['reward'])} to **{safe(owed['who'])}** for {safe(owed['what'])} ({interaction.user.mention}).", view=None)


class ClaimView(discord.ui.View):
    """For bounties the plugin can't judge."""

    def __init__(self, organiser):
        super().__init__(timeout=None)
        self.organiser = organiser

    @discord.ui.button(label="Claim", style=discord.ButtonStyle.success, custom_id="bounty:claim")
    async def claim(self, interaction, button):
        store = self.organiser.store
        bounty = store.get("bounties", message=interaction.message.id)
        if bounty is None or bounty["state"] != "open":
            await say(interaction, "This bounty has closed.")
            return
        if store.find("claims", bounty=bounty["id"], user=interaction.user.id):
            await say(interaction, "Staff are already looking at your claim.")
            return
        await interaction.response.defer(ephemeral=True)
        desk = self.organiser.channel(store.paper(bounty["guild"]), "editor_channel")
        message = await desk.send(f"{interaction.user.mention} says they've done this bounty: **{safe(clan.bounty_text(bounty))}**.", view=DecideView(self.organiser))
        store.add("claims", message=message.id, bounty=bounty["id"], user=interaction.user.id, name=interaction.user.display_name)
        await say(interaction, "Sent to staff. If you have a screenshot, please post it so they can check.")


class DecideView(StaffView):
    @discord.ui.button(label="They did it", style=discord.ButtonStyle.success, custom_id="claim:yes")
    async def yes(self, interaction, button):
        claim = self.store.get("claims", message=interaction.message.id)
        bounty = self.store.get("bounties", id=claim["bounty"]) if claim else None
        if bounty is None or bounty["state"] != "open":
            await say(interaction, "This bounty has already closed.")
            return
        await interaction.response.edit_message(content=f"{interaction.user.mention} approved {safe(claim['name'])}'s claim.", view=None)
        await self.organiser.win(self.store.paper(bounty["guild"]), bounty, claim["name"])

    @discord.ui.button(label="Not yet", style=discord.ButtonStyle.secondary, custom_id="claim:no")
    async def no(self, interaction, button):
        claim = self.store.get("claims", message=interaction.message.id)
        if claim:
            self.store.db.execute("DELETE FROM claims WHERE message = ?", (interaction.message.id,))
        await interaction.response.edit_message(content=f"{interaction.user.mention} turned down {safe(claim['name']) if claim else 'a'}'s claim.", view=None)


class StaffCommands(app_commands.Group):
    def __init__(self, organiser, name, description):
        super().__init__(name=name, description=description)
        self.organiser, self.store = organiser, organiser.store

    async def paper_for_staff(self, interaction):
        paper = self.store.paper(interaction.guild_id)
        if paper is None:
            await say(interaction, f"Nothing is set up yet. An admin can run /{COMMAND} setup.")
        elif not self.organiser.bot.is_editor(interaction):
            await say(interaction, "Only the clan's editors can do that.")
        else:
            return paper
        return None

    async def on_error(self, interaction, error):
        log.error("A command failed", exc_info=error)
        await say(interaction, "Something went wrong. Check that I can post in the events channel and manage events.")


class EventCommands(StaffCommands):
    def __init__(self, organiser):
        super().__init__(organiser, "event", "Run clan events")

    @app_commands.command(description="Editors: plan an event without a poll")
    @app_commands.describe(what="A boss or skill to compete in, or any other name", when="Like: sat 14:00, tomorrow 7pm, 2026-12-30 18:00",
                           hours="How long it lasts", buy_in="Optional, like 1m. Only for most kills or most XP")
    async def new(self, interaction, what: app_commands.Range[str, 3, 55], when: str, hours: app_commands.Range[int, 1, 168] = 24, buy_in: str = ""):
        paper = await self.paper_for_staff(interaction)
        if paper is None:
            return
        start = clan.when(when, self.organiser.local(paper, time.time()))
        kind, target = clan.goal(wire.plain(what, 55))
        amount = clan.gp(buy_in) if buy_in else 0
        if start is None:
            await say(interaction, "I couldn't read that time, or it has passed. Try something like: sat 14:00, tomorrow 7pm.")
        elif not target:
            await say(interaction, "Please use plain letters and numbers in the name.")
        elif amount is None:
            await say(interaction, "Please give the buy-in as an amount like 500k or 2m.")
        elif amount and kind == "other":
            await say(interaction, SKILL_ONLY)
        else:
            await interaction.response.defer(ephemeral=True)
            event = await self.organiser.create(paper, clan.title(kind, target), kind, target, int(start.timestamp()), hours, amount, "**New clan event!**")
            await say(interaction, f"Done! **{safe(event['title'])}** starts <t:{event['starts']}:F>. You can move or cancel it in Discord's events list.")

    @app_commands.command(description="Editors: change the weekly poll and event times")
    @app_commands.choices(poll_day=[app_commands.Choice(name=name, value=i) for i, name in enumerate(DAYS)],
                          event_day=[app_commands.Choice(name=name, value=i) for i, name in enumerate(DAYS)])
    async def schedule(self, interaction, poll_day: Optional[int] = None, event_day: Optional[int] = None,
                       event_hour: Optional[app_commands.Range[int, 0, 23]] = None, hours: Optional[app_commands.Range[int, 1, 168]] = None,
                       world: Optional[app_commands.Range[int, 301, 999]] = None, weekly_poll: Optional[bool] = None,
                       weekly_bounty: Optional[bool] = None):
        paper = await self.paper_for_staff(interaction)
        if paper is None:
            return
        changes = dict(poll_day=poll_day, event_day=event_day, event_hour=event_hour, event_length=hours, world=world,
                       polls=weekly_poll, bot_bounties=weekly_bounty)
        changes = {name: int(value) for name, value in changes.items() if value is not None}
        if changes:
            self.store.save_paper(paper["guild"], **changes)
            paper = self.store.paper(paper["guild"])
        await say(interaction, (
            (f"The poll opens on {DAYS[paper['poll_day']]}s and stays open for two days." if paper["polls"] else "The weekly poll is off.")
            + f" Events start on {DAYS[paper['event_day']]}s at {paper['event_hour']}:00 on world {paper['world']}, for {paper['event_length']} hours."
            + f" The weekly bounty is {'on' if paper['bot_bounties'] else 'off'}."))


class BountyCommands(StaffCommands):
    def __init__(self, organiser):
        super().__init__(organiser, "bounty", "Clan bounties")

    @app_commands.command(description="Editors: post a bounty")
    @app_commands.describe(goal="What kind of bounty", target="A boss, item, skill, or what to do", reward="Like 5m gp or a bond",
                           amount="How many kills, how much XP, or which level", days="How long it stays open")
    @app_commands.choices(goal=[app_commands.Choice(name=name, value=value) for name, value in (
        ("Kill a boss", "kills"), ("Get a drop", "drop"), ("Earn XP", "xp"), ("Reach a level", "level"), ("Anything else", "other"))])
    async def new(self, interaction, goal: str, target: app_commands.Range[str, 2, 100], reward: app_commands.Range[str, 1, 60],
                  amount: str = "1", days: app_commands.Range[int, 1, 60] = 7):
        paper = await self.paper_for_staff(interaction)
        if paper is None:
            return
        target, reward, number = wire.plain(target, 100), wire.plain(reward), clan.gp(amount)
        if goal == "kills":
            target = bosses.boss_of(target)
        elif goal in ("xp", "level"):
            target = next((skill for skill in clan.SKILLS if skill.lower() == target.lower()), None)
        if not target or not reward:
            await say(interaction, {"kills": "I don't know that boss. Check the spelling.", "xp": "I don't know that skill.",
                                    "level": "I don't know that skill."}.get(goal, "Please use plain letters and numbers."))
        elif number is None or goal == "level" and not 2 <= number <= 99:
            await say(interaction, "That amount doesn't look right. Try a number like 50, or 500k for XP.")
        elif len(self.store.find("bounties", guild=paper["guild"], state="open")) >= MAX_OPEN:
            await say(interaction, f"There are {MAX_OPEN} bounties open already. Close one first.")
        else:
            await interaction.response.defer(ephemeral=True)
            await self.organiser.post_bounty(paper, goal, target, number, reward, days)
            await say(interaction, "Posted!")

    @app_commands.command(description="Editors: close a bounty early")
    async def close(self, interaction, bounty: int):
        paper = await self.paper_for_staff(interaction)
        if paper is None:
            return
        row = self.store.get("bounties", id=bounty, guild=paper["guild"])
        if row is None or not self.store.move("bounties", bounty, "open", "ended"):
            await say(interaction, "That bounty isn't open.")
            return
        await interaction.response.defer(ephemeral=True)
        if channel := self.organiser.channel(paper, "event_channel"):
            await self.organiser.close_message(channel, row, "Closed by staff.")
        await say(interaction, "Closed.")

    @close.autocomplete("bounty")
    async def open_bounties(self, interaction, typed: str):
        return [app_commands.Choice(name=clan.bounty_text(b)[:100], value=b["id"])
                for b in self.store.find("bounties", guild=interaction.guild_id, state="open") if str(typed).lower() in clan.bounty_text(b).lower()][:25]
