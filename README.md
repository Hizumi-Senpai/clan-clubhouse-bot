# Clan Clubhouse bot

Runs an Old School RuneScape clan's week in Discord: event polls, reminders, scores, bounties, prize pools and a weekly
scroll of news. Members join in by linking a character from [Wise Old Man](https://wiseoldman.net), or through the
[Clan Clubhouse](https://github.com/Hizumi-Senpai/clan-clubhouse) RuneLite plugin, and choose exactly what they share.

| Front page | Roll of Honour |
| --- | --- |
| ![Sample front page](docs/sample-page-1.webp) | ![Sample second page](docs/sample-page-2.webp) |

## A week in the clan

1. **Poll.** On Mondays the bot posts a poll of event ideas, picked from what members have been doing, what they
   suggested, past favourites and one wildcard.
2. **Event.** The winner becomes a Discord event. Reminders go out an hour before and at the start, with an extra one
   in the game chat box 15 minutes before. Events staff make by hand get reminders too.
3. **Scores.** Kills and XP come from the plugin or Wise Old Man, and the bot posts results and who is owed what.
4. **Scroll.** On Sundays the bot writes a draft in the editors' channel. Editors can cut, reword or reorder anything,
   then press **Publish**. The next boss of the week begins.

## Joining

**Quickest:** `/zw link` with a character's name. Their XP, levels and boss kills then come from Wise Old Man, a public
site that tracks the hiscores. Nothing needs installing, and the last week counts if the site already knew them.

- Only linked characters are ever looked up. Editors see who linked what, and can remove a name that isn't theirs.
- Numbers change when a player logs out. The bot checks every 6 hours, every 2 hours during an event, and right before and
  after one, so earlier kills don't count. `/zw draft` checks again too.
- It can't see drops, pets, collection logs, quests, diaries or combat tasks. Those need the plugin.
- Whatever a member's plugin already shares isn't counted again.

**With the plugin:** a member presses **Join**, signs in with Discord in their browser and ticks what they'd like. There is
nothing to copy or paste. Members without the plugin can still vote, suggest, donate and write to the scroll.

## Bounties and prize pools

- Bounties for kills, drops, XP and levels are spotted automatically. Anything else gets a **Claim** button for staff to check.
- Donations and buy-ins count only once an editor presses **Received**. The bot never holds any gp.
- Prizes are split 50/30/20 between the top three, with a fifth of the pool set aside for everyone else who took part.
- Buy-ins only work for most kills or most XP. Jagex doesn't allow games of chance, so anything down to luck is free to enter.
- Never take real money.

## What gets printed

Every line comes from something a member did or said. The scribe's wording may be grand, but it never makes up a
quote, a feeling or an event. Everyone who shared news that week is named, as far as they fit. Editors can also write a lead story of their own.
The first issue after someone links a character introduces them, with their total level, best skills and favourite boss.

To print something said in Discord, right-click the message, then **Apps** and **Add to the scroll**. Your own
words go straight to the editors. Anyone else is asked by direct message first, and nothing is printed unless they
say yes.

## The Roll of Honour

- **Boss of the week:** most kills and best drops for one boss, which changes with every issue
- **Most Boss Kills** and **Most XP Gained:** the top five, with levels gained
- **Spoils of War:** the ten most valuable drops
- **Great Deeds:** diaries, combat tasks, quests, new 99s and collection log slots, by player

Every boss in the rotation gets a turn before any comes back. Wilderness bosses and ones that need a high
Slayer level are left out of the rotation, but editors can pick them with `/zw boss`. The list is in
`scroll/bosses.py`.

Only news shared through the plugin counts, so a leaderboard shows who shared the most, not the whole clan.

## Setting it up

You need a server that runs Docker, such as Unraid. Members can only join from the plugin once the bot has a web address,
but you can try everything in Discord without one.

**1. Make the bot.** In the [Discord Developer Portal](https://discord.com/developers/applications?new_application=true),
create an application. On its **Bot** page, reset and copy the token. On its **OAuth2** page, do the same for the client
secret. Keep both private.

**2. Install it.** In your server's terminal:

```sh
curl -fsSL https://raw.githubusercontent.com/Hizumi-Senpai/clan-clubhouse-bot/main/install.sh -o /tmp/clan.sh
bash /tmp/clan.sh
```

It asks for your clan's name, a command and the private values, then builds and starts the bot. On Unraid everything is
kept in `/mnt/user/appdata/clan-scroll`. Run it again to update the bot or change an answer.

**3. Invite it.** Use the link the installer prints, then run `/zw setup` in Discord and leave every box empty. The bot
makes a channel for the scroll, one for events, a private one for the editors, and a Scribe role for whoever may edit.
After that you can take away its Manage Channels and Manage Roles permissions.

Would you rather use your own channels? Untick those two permissions when you invite the bot, and pick the channels and
role in `/zw setup`. The others are needed: View Channels, Send Messages, Attach Files, Read Message History, Create
Polls, Create Events and Manage Events.

**4. Give it a web address.** Run the installer again with your address. It prints the redirect to add in Discord and
where to point the address. For a [Cloudflare tunnel](https://dash.cloudflare.com/?to=/:account/tunnels), give it the
tunnel's token too. Any other tunnel or proxy with https works as well.

**5. Check it.** Open `/health` at your address. It should say `ok`.

There is also a `docker-compose.yml` if you prefer Compose. Copy `.env.example` to `.env` and fill it in, run
`mkdir -p data && sudo chown 99:100 data`, then `docker compose up -d --build`. There, point the tunnel at
`http://scroll:8080`.

**6. Point the plugin at it.** Members put your web address under **Clan server** in the plugin's settings. To save them
that step, have your clan added to `KnownClans.java` in the plugin, and it will recognize them by itself.

## Making it yours

Your clan's name, the command and the scroll's motto are in `.env`. The scroll's own name can be changed with
`/zw setup`, and its wax seal takes its initials from there. This was made for the Zero Worries clan, so the examples below
use `/zw`. With `COMMAND=crab`, they would be `/crab join` and so on.

One copy of the bot runs one clan. It's offered as is: you're welcome to run it, but you look after your own server and
your members' data.

## Commands

| Who | Command | What it does |
| --- | --- | --- |
| Everyone | `/zw link` | Share XP and boss kills through Wise Old Man |
| | `/zw join` | How to join in |
| | `/zw week` | The boss, scores, events and bounties so far |
| | `/zw suggest` | Suggest an event for the next poll |
| | `/zw donate` | Offer gp for the next event's prize pool |
| | `/zw letter`, `/zw classified` | Send something in for the next scroll |
| | `/zw mydata`, `/zw leave` | See what is stored, or delete it all |
| Editors | `/zw event new`, `/zw event schedule` | Plan an event, or change the weekly times |
| | `/zw bounty new`, `/zw bounty close` | Post or close a bounty |
| | `/zw draft`, `/zw boss` | Write a fresh draft, or choose the next boss |
| | `/zw remove` | Remove a character and its news |
| Admins | `/zw setup` | Make or choose the channels, editors and weekly time |

## What it keeps

One SQLite file holds members' Discord IDs and character names, their news, letters and quotes, plus events, bounties,
pledges and past issues. For linked characters it also holds their latest XP and kill counts. Connection keys are stored only as fingerprints, so a copy of the file can't be used to pose as
anyone. News older than 30 days is deleted each time an issue is published. Issues already posted stay in Discord until
someone deletes them.

## Tests

`python -m unittest` runs the tests, and `python -m tests.sample FOLDER` prints a sample issue.

The parchment, borders and creatures are drawn in code, in `scroll/art.py`. The lettering is Cardo, under the SIL
Open Font License (`scroll/fonts/Cardo-OFL.txt`).
