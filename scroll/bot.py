"""The Discord side: joining, letters, drafts and publishing."""
import asyncio
import datetime
import io
import logging
import os
import time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import aiohttp
import discord
from discord import app_commands
from discord.ext import tasks

from . import bosses, clan, newsroom, organiser, press, web, wire, wiseoldman
from .clan import DAYS
from .clan_details import COMMAND, SCROLL
from .store import NameTaken, Store

log = logging.getLogger("scroll")
OLDEST_NEWS = 14 * 24 * 3600
MAX_LETTERS = 3
MAX_WORDS = 280
MAX_CHARACTERS = 5
QUIET = discord.AllowedMentions.none()


class ScrollBot(discord.Client):
    def __init__(self, store):
        intents = discord.Intents(guilds=True, guild_scheduled_events=True)
        super().__init__(intents=intents, allowed_mentions=QUIET)
        self.store = store
        self.site_runner = None
        self.tree = app_commands.CommandTree(self)
        self.organiser = organiser.Organiser(self)
        self.tracker = wiseoldman.Tracker(store, self.organiser.check_bounties)
        commands = Commands(self)
        commands.add_command(organiser.EventCommands(self.organiser))
        commands.add_command(organiser.BountyCommands(self.organiser))
        self.tree.add_command(commands)
        quote = app_commands.ContextMenu(name="Add to the scroll", callback=self.quote)
        quote.guild_only = True
        self.tree.add_command(quote)
        self.desk = asyncio.Lock()

    async def setup_hook(self):
        self.add_view(DraftView(self))
        self.add_view(AskView(self))
        for view in self.organiser.views():
            self.add_view(view)
        await self.tree.sync()
        await self.open_site()
        self.weekly.start()
        self.follow.start()

    async def on_ready(self):
        log.info("Signed in as %s", self.user)

    # The clan server

    async def open_site(self):
        url, secret = os.environ.get("PUBLIC_URL", ""), os.environ.get("DISCORD_CLIENT_SECRET", "")
        if not url.startswith("https://") or not secret:
            log.warning("Set PUBLIC_URL (starting with https://) and DISCORD_CLIENT_SECRET so members can join")
            return

        async def sign_in(code, redirect):
            """Swaps a Discord sign-in code for the id of whoever signed in."""
            form = {"grant_type": "authorization_code", "code": code, "redirect_uri": redirect,
                    "client_id": str(self.application_id), "client_secret": secret}
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
                async with session.post("https://discord.com/api/v10/oauth2/token", data=form) as reply:
                    if reply.status != 200:
                        return None
                    token = (await reply.json())["access_token"]
                async with session.get("https://discord.com/api/v10/users/@me", headers={"Authorization": f"Bearer {token}"}) as reply:
                    return int((await reply.json())["id"]) if reply.status == 200 else None

        async def find_clan(user):
            for paper in self.store.papers():
                guild = self.get_guild(paper["guild"])
                try:
                    if guild and await guild.fetch_member(user):
                        return guild.id
                except discord.NotFound:
                    continue
            return None

        site = web.Site(self.store, url, self.application_id, sign_in, find_clan, self.organiser.check_bounties)
        self.site_runner = await web.serve(site, int(os.environ.get("PORT", "8080")))
        log.info("The clan server is open at %s", url)

    # Things members said

    async def quote(self, interaction, message: discord.Message):
        """Right-click a message to print it. Nobody's words are used without their say-so."""
        paper = self.store.paper(interaction.guild_id)
        guild, author, text = interaction.guild_id, message.author, press.printable(message.clean_content)
        if paper is None:
            await say(interaction, f"The scroll isn't set up yet. An admin can run /{COMMAND} setup.")
        elif author.bot:
            await say(interaction, "Only things people said can go in the scroll.")
        elif not text or len(text) > MAX_WORDS:
            await say(interaction, f"That needs to be text, up to {MAX_WORDS} characters long.")
        elif self.store.letters_waiting(guild, author.id) >= MAX_LETTERS or self.store.being_asked(guild, author.id):
            await say(interaction, "There's enough from them waiting for the next issue already.")
        elif author.id == interaction.user.id:
            self.store.add_letter(guild, author.id, author.display_name, "quote", text)
            await say(interaction, "Got it! An editor will look at it before the next issue comes out.")
        else:
            await interaction.response.defer(ephemeral=True)
            try:
                asked = await author.send(
                    f"{interaction.user.mention} would like to put something you said in **{paper['name']}**, "
                    f"the scroll for {interaction.guild.name}:\n> {discord.utils.escape_markdown(text)}\nIs that all right with you?",
                    view=AskView(self))
            except discord.HTTPException:
                await say(interaction, "I couldn't message them to ask. They can right-click it and send it in themselves.")
                return
            self.store.ask(asked.id, guild, author.id, author.display_name, text)
            await say(interaction, f"I've asked {author.mention}. It only goes in if they say yes.")

    # Drafts

    async def draft(self, paper, edition=0):
        """Writes this week's draft and posts it for the editors."""
        async with self.desk:
            guild, now = paper["guild"], time.time()
            news = self.store.fresh_news(guild, now - OLDEST_NEWS)
            letters = self.store.letters(guild, newsroom.MAX_LETTERS)
            feats = self.store.find("feats", guild=guild)
            ending = datetime.datetime.fromtimestamp(now, ZoneInfo(paper["timezone"]))
            issue = newsroom.write_issue(news, letters, paper["name"], self.store.next_number(guild),
                                         f"{ending:%A} {ending.day} {ending:%B %Y}", paper["boss"], self.next_boss(paper), edition, feats,
                                         self.tracker.newcomers(guild))
            old = self.store.draft(guild)
            # A draft written today is this week's draft, so the timer won't write over an editor's changes
            self.store.drafted_on(guild, ending.date().isoformat())
            self.store.save_draft(guild, issue, news, letters)
            draft = self.store.draft(guild)
            channel = self.get_channel(paper["editor_channel"])
            if channel is None:
                raise RuntimeError(f"The editors' channel is missing. Run /{COMMAND} setup again.")
            message = await channel.send(DRAFT_NOTE, files=await page_files(issue), view=DraftView(self, issue))
            self.store.update_draft(draft["id"], message=message.id)
        if old and old["message"]:
            await self.retire(channel, old["message"])

    def next_boss(self, paper):
        """An editor's pick if there is one, or else whoever's turn it is."""
        if paper["next_boss"]:
            return paper["next_boss"]
        number = self.store.next_number(paper["guild"]) + 1
        boss = bosses.turn(paper["guild"], number)
        return boss if boss != paper["boss"] else bosses.turn(paper["guild"], number + 1)

    async def refresh(self, draft, issue, message):
        """Saves a changed draft and prints it again in place."""
        self.store.update_draft(draft["id"], issue=issue)
        await message.edit(content=DRAFT_NOTE, attachments=await page_files(issue), view=DraftView(self, issue))

    async def retire(self, channel, message_id):
        try:
            await channel.get_partial_message(message_id).delete()
        except discord.HTTPException:
            pass

    @tasks.loop(minutes=1)
    async def weekly(self):
        for paper in self.store.papers():
            await self.organiser.tick(paper)
            now = datetime.datetime.now(ZoneInfo(paper["timezone"]))
            today = now.date().isoformat()
            if now.weekday() == paper["day"] and now.hour >= paper["hour"] and paper["last_draft_day"] != today:
                self.store.drafted_on(paper["guild"], today)
                try:
                    await self.tracker.before_draft(paper["guild"])
                    await self.draft(paper)
                except Exception:
                    log.exception("Could not write the weekly draft for %s", paper["name"])

    @tasks.loop(minutes=1)
    async def follow(self):
        """Kept apart from the weekly clock, because asking Wise Old Man takes a while."""
        for paper in self.store.papers():
            try:
                await self.tracker.tick(paper["guild"])
            except Exception:
                log.exception("Could not refresh characters for %s", paper["name"])

    @follow.before_loop
    @weekly.before_loop
    async def before_weekly(self):
        await self.wait_until_ready()

    def is_editor(self, interaction):
        paper = self.store.paper(interaction.guild_id)
        return bool(paper) and (interaction.permissions.manage_guild
                                or any(role.id == paper["editor_role"] for role in interaction.user.roles))


DRAFT_NOTE = ("**Draft for this week.** Only editors can see it. Nothing is published until you press Publish.\n"
              "Pick any part from the list to cut it, reword it or make it the lead story.")


async def page_files(issue):
    pages = await asyncio.to_thread(press.print_pages, issue)
    return [discord.File(io.BytesIO(page), filename=f"page-{i}.webp", description=text)
            for i, (page, text) in enumerate(zip(pages, press.describe(issue)), 1)]


async def say(interaction, text, **extra):
    """Replies so that only the person who asked can see it."""
    if interaction.response.is_done():
        await interaction.followup.send(text, ephemeral=True, **extra)
    else:
        await interaction.response.send_message(text, ephemeral=True, **extra)


class DraftView(discord.ui.View):
    """The buttons under a draft. They keep working after the bot restarts."""

    def __init__(self, bot, issue=None):
        super().__init__(timeout=None)
        self.bot = bot
        for menu, parts in ((self.pick, newsroom.parts), (self.pick_board, newsroom.board_parts)):
            options = [discord.SelectOption(label=label[:100], value=key) for key, label in parts(issue or EMPTY)[:25]]
            menu.options = options or [discord.SelectOption(label="Nothing to change", value="none")]
            menu.disabled = issue is not None and not options

    async def interaction_check(self, interaction):
        if not self.bot.is_editor(interaction):
            await say(interaction, "Only the scroll's editors can do that.")
            return False
        draft = self.bot.store.draft(interaction.guild_id)
        if draft is None or draft["message"] != interaction.message.id:
            await say(interaction, f"This draft is out of date. Run /{COMMAND} draft for a new one.")
            return False
        return True

    @discord.ui.select(custom_id="scroll:pick", placeholder="Change the front page...",
                       options=[discord.SelectOption(label="Nothing to change", value="none")])
    async def pick(self, interaction, select):
        await self.choose(interaction, select.values[0])

    @discord.ui.select(custom_id="scroll:board", placeholder="Cut something from the second page...",
                       options=[discord.SelectOption(label="Nothing to change", value="none")])
    async def pick_board(self, interaction, select):
        await self.choose(interaction, select.values[0])

    async def choose(self, interaction, key):
        issue = self.bot.store.draft(interaction.guild_id)["content"]
        labels = dict(newsroom.parts(issue) + newsroom.board_parts(issue))
        if key not in labels:
            await say(interaction, "That part has already gone.")
            return
        await say(interaction, f"**{discord.utils.escape_markdown(labels[key])}**",
                  view=PartView(self.bot, key, interaction.message, newsroom.wording(issue, key)))

    @discord.ui.button(label="Publish", style=discord.ButtonStyle.success, custom_id="scroll:publish")
    async def publish(self, interaction, button):
        await interaction.response.defer()
        store = self.bot.store
        async with self.bot.desk:
            paper, draft = store.paper(interaction.guild_id), store.draft(interaction.guild_id)
            if draft is None or draft["message"] != interaction.message.id:
                await say(interaction, "This draft is out of date.")
                return
            channel = self.bot.get_channel(paper["news_channel"])
            if channel is None:
                await say(interaction, f"The scroll's channel is missing. Run /{COMMAND} setup again.")
                return
            issue = draft["content"]
            title = discord.utils.escape_markdown(f"{issue['paper']}, No. {issue['number']}")
            try:
                posted = await channel.send(
                    f"**{title}** is out! The next boss of the week is **{issue['next_boss']}**. Good luck!",
                    files=await page_files(issue))
            except discord.HTTPException as error:
                await say(interaction, f"Discord wouldn't let me post in {channel.mention}: {error.text}")
                return
            store.publish(draft)
        await interaction.edit_original_response(content=f"Published by {interaction.user.mention}: {posted.jump_url}",
                                                 view=None)

    @discord.ui.button(label="New wording", style=discord.ButtonStyle.secondary, custom_id="scroll:again")
    async def again(self, interaction, button):
        await interaction.response.defer()
        edition = self.bot.store.draft(interaction.guild_id)["content"]["edition"] + 1
        await self.bot.draft(self.bot.store.paper(interaction.guild_id), edition)

    @discord.ui.button(label="Write the lead story", style=discord.ButtonStyle.secondary, custom_id="scroll:write")
    async def write(self, interaction, button):
        await interaction.response.send_modal(StoryForm(self.bot, interaction.message))


class StoryForm(discord.ui.Modal, title="Write the lead story"):
    """For news only an editor knows, like a welcome to the first issue."""

    def __init__(self, bot, message):
        super().__init__()
        self.bot, self.message = bot, message
        self.headline = discord.ui.TextInput(label="Headline", max_length=100, placeholder="The first scroll is here")
        self.body = discord.ui.TextInput(label="Story", max_length=500, style=discord.TextStyle.paragraph)
        self.add_item(self.headline)
        self.add_item(self.body)

    async def on_submit(self, interaction):
        headline, text = press.printable(self.headline.value).strip(), press.printable(self.body.value).strip()
        if not headline or not text:
            await say(interaction, "The printing press can only manage letters, numbers and punctuation.")
            return
        await interaction.response.defer()
        async with self.bot.desk:
            draft = self.bot.store.draft(interaction.guild_id)
            if draft is None or draft["message"] != self.message.id or not self.bot.is_editor(interaction):
                await say(interaction, "This draft is out of date, so I couldn't add your story.")
                return
            newsroom.write_story(draft["content"], headline, text)
            await self.bot.refresh(draft, draft["content"], self.message)


class AskView(discord.ui.View):
    """Asks someone whether their words may be printed. Only they can see the question."""

    def __init__(self, bot):
        super().__init__(timeout=None)
        self.bot = bot

    async def answer(self, interaction, yes):
        done = self.bot.store.answer(interaction.message.id, yes)
        reply = (f"Thank you! An editor will look at it before the next issue. Run /{COMMAND} leave in the server if you change "
                 "your mind." if yes else "No problem. It won't be printed, and I've deleted it.")
        await interaction.response.edit_message(content=reply if done else "This isn't needed any more.", view=None)

    @discord.ui.button(label="Print it", style=discord.ButtonStyle.success, custom_id="scroll:quote:yes")
    async def yes(self, interaction, button):
        await self.answer(interaction, True)

    @discord.ui.button(label="No thanks", style=discord.ButtonStyle.secondary, custom_id="scroll:quote:no")
    async def no(self, interaction, button):
        await self.answer(interaction, False)


class PartView(discord.ui.View):
    """What an editor can do with one part of a draft."""

    def __init__(self, bot, key, message, wording):
        super().__init__(timeout=300)
        self.bot, self.key, self.message, self.wording = bot, key, message, wording
        if not key.startswith("stories:") or key == "stories:0":
            self.remove_item(self.lead)
        if wording[1] is None:
            self.remove_item(self.reword)

    async def change(self, interaction, edit):
        await interaction.response.defer()
        store = self.bot.store
        async with self.bot.desk:
            draft = store.draft(interaction.guild_id)
            # The list moves when something is cut, so make sure this is still the same part
            try:
                current = draft is not None and draft["message"] == self.message.id \
                    and newsroom.wording(draft["content"], self.key) == self.wording
            except KeyError:
                current = False
            if not current or not self.bot.is_editor(interaction):
                await interaction.edit_original_response(content="The draft has changed since. Please pick again.", view=None)
                return
            issue = draft["content"]
            edit(issue)
            await self.bot.refresh(draft, issue, self.message)
        await interaction.edit_original_response(content="Done. The draft is updated.", view=None)

    @discord.ui.button(label="Cut it", style=discord.ButtonStyle.danger)
    async def cut(self, interaction, button):
        await self.change(interaction, lambda issue: newsroom.cut(issue, self.key))

    @discord.ui.button(label="Reword it", style=discord.ButtonStyle.primary)
    async def reword(self, interaction, button):
        await interaction.response.send_modal(RewordForm(self))

    @discord.ui.button(label="Make it the lead", style=discord.ButtonStyle.secondary)
    async def lead(self, interaction, button):
        await self.change(interaction, lambda issue: newsroom.make_lead(issue, self.key))


class RewordForm(discord.ui.Modal, title="Reword it"):
    def __init__(self, part):
        super().__init__()
        self.part = part
        title, text = part.wording
        self.headline = None
        if title is not None:
            self.headline = discord.ui.TextInput(label="Headline", default=title, max_length=100)
            self.add_item(self.headline)
        self.body = discord.ui.TextInput(label="Text", default=text, max_length=500, style=discord.TextStyle.paragraph)
        self.add_item(self.body)

    async def on_submit(self, interaction):
        title = self.headline.value if self.headline else None
        await self.part.change(interaction, lambda issue: newsroom.reword(issue, self.part.key, title, self.body.value))


class Commands(app_commands.Group):
    def __init__(self, bot):
        super().__init__(name=COMMAND, description="The clan scroll", guild_only=True)
        self.bot, self.store = bot, bot.store

    async def on_error(self, interaction, error):
        log.error("/%s failed", interaction.command.qualified_name if interaction.command else COMMAND, exc_info=error)
        await say(interaction, "Something went wrong while writing the scroll. Check that I can still see and post in the "
                               "scroll's channels.")

    async def paper(self, interaction, editors_only=False):
        paper = self.store.paper(interaction.guild_id)
        if paper is None:
            await say(interaction, f"The scroll isn't set up yet. An admin can run /{COMMAND} setup.")
        elif editors_only and not self.bot.is_editor(interaction):
            await say(interaction, "Only the scroll's editors can do that.")
        else:
            return paper
        return None

    @app_commands.command(description="Share your XP and boss kills through Wise Old Man, a public tracking site. No plugin needed")
    @app_commands.describe(name="Your character's name")
    async def link(self, interaction, name: app_commands.Range[str, 1, 12]):
        paper = await self.paper(interaction)
        if paper is None:
            return
        name = " ".join(name.replace("_", " ").split())
        mine = self.store.characters(interaction.guild_id, interaction.user.id)
        if not wire.valid_character(name):
            await say(interaction, "That doesn't look like a RuneScape name.")
            return
        if len(mine) >= MAX_CHARACTERS and all(wire.same_name(m["rsn"]) != wire.same_name(name) for m in mine):
            await say(interaction, f"You can have up to {MAX_CHARACTERS} characters.")
            return
        if self.store.is_linked(interaction.guild_id, name):
            await say(interaction, "That character is already linked.")
            return
        await interaction.response.defer(ephemeral=True)
        try:
            shown, news = await self.bot.tracker.link(interaction.guild_id, interaction.user.id, name)
        except wiseoldman.NotLinked as error:
            await say(interaction, str(error))
            return
        except wiseoldman.Unavailable:
            await say(interaction, "Wise Old Man isn't answering at the moment. Please try again in a few minutes.")
            return
        except NameTaken:
            await say(interaction, "Someone else here has already added that character. If it's yours, ask an editor to remove it.")
            return
        xp, kills = (sum(n.amount for n in news if n.kind == kind) for kind in ("xp", "kills"))
        week = (f"Your last week so far: {newsroom.short(xp)} XP and {kills:,} boss kill{'s' * (kills != 1)}." if xp or kills
                else "I'll count your XP and boss kills from now on.")
        safe = discord.utils.escape_markdown(shown)
        await say(interaction, (
            f"Linked **{safe}**. {week}\nYour numbers update when you log out, and I check a few times a day. "
            f"Run /{COMMAND} leave to stop and delete them."))
        desk = self.bot.get_channel(paper["editor_channel"])
        if desk:
            try:
                await desk.send(f"{interaction.user.mention} linked **{safe}** through Wise Old Man. If that isn't their character, "
                                f"use /{COMMAND} remove.")
            except discord.HTTPException:
                log.warning("Could not tell the editors about a linked character")

    @app_commands.command(description="How to join in, with or without RuneLite")
    async def join(self, interaction):
        paper = await self.paper(interaction)
        if paper is None:
            return
        names = [m["rsn"] for m in self.store.characters(interaction.guild_id, interaction.user.id)]
        await say(interaction, (
            (f"You've joined as {', '.join(names)}.\n\n" if names else "")
            + f"**Quickest:** use **/{COMMAND} link** with your character's name. It shares your XP, levels and boss kills through Wise "
              "Old Man, and needs no plugin.\n\n"
            + ("**For drops, pets, quests and more:**\n1. In RuneLite, install **Clan Clubhouse** from the Plugin Hub.\n"
              "2. Log in to your character, open the Clubhouse panel and press **Join**.\n"
              "3. Your browser opens. Sign in with Discord and pick what you'd like. That's it!\n\n" if self.bot.site_runner else "")
            + f"You can also vote, use **/{COMMAND} suggest**, donate, and send letters to the scroll."))

    @app_commands.command(description="Suggest something for the next event poll")
    async def suggest(self, interaction, idea: app_commands.Range[str, 3, 55]):
        if await self.paper(interaction) is None:
            return
        idea = wire.plain(idea, 55)
        if len(idea) < 3:
            await say(interaction, "Please use plain letters and numbers.")
            return
        self.store.idea(interaction.guild_id, interaction.user.id, idea)
        kind, target = clan.goal(idea)
        await say(interaction, f"Got it: **{discord.utils.escape_markdown(clan.title(kind, target))}**. It'll be considered for the next poll. "
                               "Suggesting something else replaces it.")

    @app_commands.command(description="Donate gp to the next event's prize pool")
    async def donate(self, interaction, amount: str):
        if await self.paper(interaction):
            await self.bot.organiser.donate(interaction, amount)

    @app_commands.command(description="Leave the scroll and delete everything it has about you")
    async def leave(self, interaction):
        names = self.store.leave(interaction.guild_id, interaction.user.id)
        await say(interaction, (
            f"Done. I've deleted {', '.join(names)}, your unpublished news and your letters. The plugin is disconnected. "
            "Issues already published stay up, so ask an editor if you'd like one taken down.") if names
            else "You hadn't joined. I've deleted any letters you'd sent in.")

    @app_commands.command(description="See what the scroll has stored about you")
    async def mydata(self, interaction):
        names = [m["rsn"] for m in self.store.characters(interaction.guild_id, interaction.user.id)]
        kinds = {"drop": "drops", "pet": "pets", "clog": "collection log items", "level": "level-ups",
                 "quest": "quests", "xp": "XP totals", "task": "combat tasks", "diary": "diaries", "kills": "boss kill counts", "deaths": "death counts"}
        news = [f"{row['count']} {kinds[row['kind']]}" for row in self.store.news_about(interaction.guild_id, interaction.user.id)]
        letters = self.store.letters_waiting(interaction.guild_id, interaction.user.id)
        await say(interaction, (
            f"**Characters:** {', '.join(names) or 'none'}\n**News:** {', '.join(news) or 'none'}\n"
            f"**Letters and quotes waiting:** {letters}\nNews is deleted after 30 days, once an issue comes out."))

    async def add_letter(self, interaction, kind, text):
        if await self.paper(interaction) is None:
            return
        text = " ".join(press.printable(text).split())
        if not text:
            await say(interaction, "The printing press can only manage letters, numbers and punctuation.")
        elif self.store.letters_waiting(interaction.guild_id, interaction.user.id) >= MAX_LETTERS:
            await say(interaction, f"You already have {MAX_LETTERS} waiting for the next issue.")
        else:
            self.store.add_letter(interaction.guild_id, interaction.user.id, interaction.user.display_name, kind, text)
            await say(interaction, "Got it! An editor will look at it before the next issue comes out.")

    @app_commands.command(description="Write a letter to the editor. It may be printed with your Discord name")
    async def letter(self, interaction, text: app_commands.Range[str, 3, MAX_WORDS]):
        await self.add_letter(interaction, "letter", text)

    @app_commands.command(description="Place a classified ad. It may be printed with your Discord name")
    async def classified(self, interaction, text: app_commands.Range[str, 3, MAX_WORDS]):
        await self.add_letter(interaction, "classified", text)

    @app_commands.command(description="Editors: write a fresh draft of this week's issue")
    async def draft(self, interaction):
        paper = await self.paper(interaction, editors_only=True)
        if paper is None:
            return
        await interaction.response.defer(ephemeral=True)
        await self.bot.tracker.before_draft(interaction.guild_id)
        await self.bot.draft(paper)
        note = f"The draft is in <#{paper['editor_channel']}>."
        links = self.store.links(interaction.guild_id)
        if links and not self.store.fresh_news(interaction.guild_id, time.time() - OLDEST_NEWS):
            note += (f"\n\nI checked {len(links)} linked character{'s' * (len(links) != 1)}, and there's no XP or kills to print yet. "
                     "If Wise Old Man wasn't already tracking someone, their count starts when they link. The game only shares new "
                     "numbers after you log out, so play a little, log out and run this again.")
        await say(interaction, note)

    @app_commands.command(description="See the boss of the week and how everyone is doing so far")
    async def week(self, interaction):
        paper = await self.paper(interaction)
        if paper is None:
            return
        news = self.store.fresh_news(interaction.guild_id, time.time() - OLDEST_NEWS)
        lines = []
        for board in newsroom.boards(news, paper["boss"]):
            if board["title"] in ("Spoils of War", "Great Deeds"):
                continue
            lines.append(f"### {board['title']}")
            for heading, rows, empty in board["groups"]:
                lines += [f"**{heading}**"] if heading else []
                lines += [f"{i}. {discord.utils.escape_markdown(' '.join(filter(None, (name, score, f'({small})' if small else ''))))}"
                          for i, (name, score, small) in enumerate(rows, 1)] or [empty]
        lines += self.bot.organiser.coming_up(interaction.guild_id)
        await say(interaction, "\n".join(lines)[:1900])

    @app_commands.command(description="Editors: choose next week's boss, instead of the one whose turn it is")
    @app_commands.describe(name="Start typing a boss", this_week="Change this week's boss instead")
    async def boss(self, interaction, name: str, this_week: bool = False):
        paper = await self.paper(interaction, editors_only=True)
        if paper is None:
            return
        boss = bosses.boss_of(name)
        if boss is None:
            await say(interaction, "I don't know that boss. Pick one from the list as you type.")
            return
        await interaction.response.defer(ephemeral=True)
        async with self.bot.desk:
            if this_week:
                self.store.set_boss(interaction.guild_id, this_week=boss)
            else:
                self.store.set_boss(interaction.guild_id, next_week=boss)
            draft = self.store.draft(interaction.guild_id)
            channel = self.bot.get_channel(paper["editor_channel"])
            if draft and draft["message"] and channel and not this_week:
                issue = {**draft["content"], "next_boss": boss}
                await self.bot.refresh(draft, issue, channel.get_partial_message(draft["message"]))
        note = f" Run /{COMMAND} draft if you want the current draft to use it." if this_week and draft else ""
        await say(interaction, f"{'This' if this_week else 'Next'} week's boss is **{boss}**.{note}")

    @boss.autocomplete("name")
    async def boss_names(self, interaction, typed: str):
        found = [boss for boss in sorted(bosses.ALL) if typed.lower() in boss.lower()]
        return [app_commands.Choice(name=boss, value=boss) for boss in found[:25]]

    @app_commands.command(description="Editors: remove a character and delete its news")
    async def remove(self, interaction, character: str):
        if await self.paper(interaction, editors_only=True):
            found = self.store.remove_character(interaction.guild_id, character)
            await say(interaction, "Removed, and their plugin is disconnected." if found else "Nobody has joined with that name.")

    @app_commands.command(description="Admins: set up the scroll, or change its settings")
    @app_commands.describe(
        scroll="Where the weekly scroll is published. Leave empty and I'll make one",
        events="Where polls, events and bounties go. Leave empty and I'll make one",
        editors="A private channel for drafts, donations and claims. Leave empty and I'll make one",
        editor_role="Who can edit, publish and run events. Leave empty and I'll make one",
        name="What the scroll is called", day="When the draft is written", hour="Hour of the day, 0 to 23",
        timezone="For example America/Chicago")
    @app_commands.choices(day=[app_commands.Choice(name=name, value=i) for i, name in enumerate(DAYS)])
    async def setup(self, interaction, scroll: discord.TextChannel | None = None, events: discord.TextChannel | None = None,
                    editors: discord.TextChannel | None = None, editor_role: discord.Role | None = None,
                    name: app_commands.Range[str, 3, 40] | None = None, day: int | None = None,
                    hour: app_commands.Range[int, 0, 23] | None = None, timezone: str | None = None):
        if not interaction.permissions.manage_guild:
            await say(interaction, "You need the Manage Server permission for that.")
            return
        await interaction.response.defer(ephemeral=True)
        # Anything left empty stays as it was
        server, old = interaction.guild, self.store.paper(interaction.guild_id)
        if old:
            scroll = scroll or server.get_channel(old["news_channel"])
            events = events or server.get_channel(old["event_channel"])
            editors = editors or server.get_channel(old["editor_channel"])
            editor_role = editor_role or server.get_role(old["editor_role"])
        name = press.printable(name or (old["name"] if old else SCROLL))
        day = day if day is not None else old["day"] if old else 6
        hour = hour if hour is not None else old["hour"] if old else 18
        timezone = timezone or (old["timezone"] if old else "America/Chicago")
        problem = self.settings_problem(server, name, timezone)
        if problem:
            await say(interaction, problem)
            return
        made = []
        if not (scroll and events and editors and editor_role):
            can = server.me.guild_permissions
            if not (can.manage_channels and can.manage_roles):
                await say(interaction, "Pick all three channels and the editors' role, or give me the Manage Channels and Manage "
                                       "Roles permissions and I'll make them for you.")
                return
            try:
                scroll, events, editors, editor_role = await self.make_missing(
                    interaction, made, scroll, events, editors, editor_role)
            except discord.HTTPException as error:
                await self.undo(made)
                await say(interaction, f"Discord wouldn't let me make the channels: {error.text}")
                return
        problem = self.channel_problem(server, scroll, events, editors, editor_role)
        if problem:
            await self.undo(made)
            await say(interaction, problem)
            return
        guild, new = interaction.guild_id, old is None
        settings = dict(name=name, news_channel=scroll.id, editor_channel=editors.id, event_channel=events.id,
                        editor_role=editor_role.id, day=day, hour=hour, timezone=timezone)
        self.store.save_paper(guild, **settings, **({"boss": bosses.turn(guild, 1)} if new else {}))
        now = datetime.datetime.now(ZoneInfo(timezone))
        if now.weekday() == day and now.hour >= hour:
            # Too late for today, so the first draft comes next week
            self.store.drafted_on(guild, now.date().isoformat())
        paper = self.store.paper(guild)
        await say(interaction, (
            f"All set. Drafts arrive in {editors.mention} on {DAYS[day]}s at {hour}:00 ({timezone}), and nothing is published in "
            f"{scroll.mention} until an editor approves it.\nThis week's boss is **{paper['boss']}**. The event poll opens on "
            f"{DAYS[paper['poll_day']]}s in {events.mention}. Change that with /{COMMAND} event schedule.\nMembers can run /{COMMAND} join."
            + (f"\n\nI made {', '.join(thing.mention for thing in made)}. You can take away my Manage Channels and Manage Roles "
               "permissions now, since I only needed them for this." if made else "")), allowed_mentions=discord.AllowedMentions.none())

    @staticmethod
    async def make_missing(interaction, made, scroll, events, editors, editor_role):
        """Makes whichever channels and role weren't picked. Each one is added to made, so it can be undone."""
        server, everyone, me = interaction.guild, interaction.guild.default_role, interaction.guild.me
        see = discord.PermissionOverwrite(view_channel=True, send_messages=True, attach_files=True, read_message_history=True)
        if not editor_role:
            editor_role = await server.create_role(name="Scribe", mentionable=False, reason="Set up the clan scroll")
            made.append(editor_role)
            await interaction.user.add_roles(editor_role, reason="Set up the clan scroll")
        if not scroll:
            scroll = await server.create_text_channel("clan-scroll", topic="The clan's weekly scroll", overwrites={
                everyone: discord.PermissionOverwrite(send_messages=False), me: see})
            made.append(scroll)
        if not events:
            events = await server.create_text_channel("clan-events", topic="Polls, events and bounties", overwrites={me: see})
            made.append(events)
        if not editors:
            editors = await server.create_text_channel("scroll-desk", topic="Drafts, donations and claims, for editors only", overwrites={
                everyone: discord.PermissionOverwrite(view_channel=False), editor_role: see, me: see})
            made.append(editors)
        return scroll, events, editors, editor_role

    @staticmethod
    async def undo(made):
        for thing in reversed(made):
            try:
                await thing.delete(reason="Setup didn't finish")
            except discord.HTTPException:
                log.warning("Couldn't remove %s after setup failed", thing.name)

    @staticmethod
    def settings_problem(guild, name, timezone):
        try:
            ZoneInfo(timezone)
        except (ZoneInfoNotFoundError, ValueError):
            return "I don't know that timezone. Try something like America/Chicago."
        if not name:
            return "Please use plain letters and numbers in the name."
        if not (guild.me.guild_permissions.create_events and guild.me.guild_permissions.manage_events):
            return "I need the Create Events and Manage Events permissions."
        return None

    @staticmethod
    def channel_problem(guild, scroll, events, editors, editor_role):
        if editors.id in (scroll.id, events.id):
            return "The editors need a channel of their own."
        if editor_role.is_default():
            return "Please pick a real role for the editors, not @everyone."
        if editors.permissions_for(guild.default_role).view_channel:
            return f"{editors.mention} has to be private first. Everyone can see it at the moment."
        for channel in (scroll, events, editors):
            can = channel.permissions_for(guild.me)
            if not (can.view_channel and can.send_messages and can.attach_files and can.read_message_history):
                return f"I need to be able to view, post, attach files and read history in {channel.mention}."
        if not events.permissions_for(guild.me).send_polls:
            return f"I need the Create Polls permission in {events.mention}."
        return None


EMPTY = {"stories": [], "briefs": [], "awards": [], "letters": [], "boards": []}


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    token = os.environ.get("DISCORD_TOKEN")
    if not token:
        raise SystemExit("Set DISCORD_TOKEN to your bot's token.")
    ScrollBot(Store(os.environ.get("DATABASE", "scroll.db"))).run(token, log_handler=None)


if __name__ == "__main__":
    main()
