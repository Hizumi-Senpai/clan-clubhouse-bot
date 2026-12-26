# Clan Clubhouse bot

Runs an Old School RuneScape clan's week in Discord: event polls, reminders, scores, bounties, prize pools and a weekly
scroll of news. Members join in through the [Clan Clubhouse](https://github.com/Hizumi-Senpai/clan-clubhouse)
RuneLite plugin, and choose exactly what they share.

| Front page | Roll of Honour |
| --- | --- |
| ![Sample front page](docs/sample-page-1.webp) | ![Sample second page](docs/sample-page-2.webp) |

## A week in the clan

1. **Poll.** On Mondays the bot posts a poll of event ideas, picked from what members have been doing, what they
   suggested, past favourites and one wildcard.
2. **Event.** The winner becomes a Discord event. Reminders go out an hour before and at the start, with an extra one
   in the game chat box 15 minutes before. Events staff make by hand get reminders too.
3. **Scores.** The plugin counts kills and XP, and the bot posts results and who is owed what.
4. **Scroll.** On Sundays the bot writes a draft in the editors' channel. Editors can cut, reword or reorder anything,
   then press **Publish**. The next boss of the week begins.

## Joining

A member presses **Join** in the plugin, signs in with Discord in their browser and ticks what they'd like. There is
nothing to copy or paste. Members without the plugin can still vote, suggest, donate and write to the scroll.

## Bounties and prize pools

- Bounties for kills, drops, XP and levels are spotted automatically. Anything else gets a **Claim** button for staff to check.
- Donations and buy-ins count only once an editor presses **Received**. The bot never holds any gp.
- Prizes are split 50/30/20 between the top three, with a fifth of the pool set aside for everyone else who took part.
- Buy-ins only work for most kills or most XP. Jagex doesn't allow games of chance, so anything down to luck is free to enter.
- Never take real money.

## What gets printed

Every line comes from something a member did or said. The scribe's wording may be grand, but it never makes up a
quote, a feeling or an event. Everyone who shared news that week is named, as far as they fit.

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

**1. Make the bot.** In the [Discord Developer Portal](https://discord.com/developers/applications), create an
application. Copy the token from its **Bot** page and the client secret from its **OAuth2** page. Keep both private.

**2. Give it a web address.** In Cloudflare, create a tunnel and copy its token. Add a public hostname, such as
`clan.your-domain.com`, that points to `http://scroll:8080`. Another tunnel or proxy with https works too.

**3. Finish the Discord side.** On the **OAuth2** page, add the redirect `https://clan.your-domain.com/callback`. Then make
an invite link with the `bot` and `applications.commands` scopes and these permissions: View Channels, Send Messages,
Attach Files, Read Message History, Create Polls, Create Events and Manage Events.

**4. Run it.**

```sh
cp .env.example .env    # then fill in your clan and the four private values
mkdir -p data && sudo chown 99:100 data
docker compose up -d --build
```

On Unraid, point the volume in `docker-compose.yml` at `/mnt/user/appdata/clan-scroll`. Open
`https://clan.your-domain.com/health` to check that it answers `ok`.

**5. Set up the channels.** Make three: one for the scroll, one for events and bounties, and a private one for the
editors. Give the bot access to all three, then run `/zw setup`.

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
| Everyone | `/zw join` | How to join in |
| | `/zw week` | The boss, scores, events and bounties so far |
| | `/zw suggest` | Suggest an event for the next poll |
| | `/zw donate` | Offer gp for the next event's prize pool |
| | `/zw letter`, `/zw classified` | Send something in for the next scroll |
| | `/zw mydata`, `/zw leave` | See what is stored, or delete it all |
| Editors | `/zw event new`, `/zw event schedule` | Plan an event, or change the weekly times |
| | `/zw bounty new`, `/zw bounty close` | Post or close a bounty |
| | `/zw draft`, `/zw boss` | Write a fresh draft, or choose the next boss |
| | `/zw remove` | Remove a character and its news |
| Admins | `/zw setup` | Choose channels, editors and the weekly time |

## What it keeps

One SQLite file holds members' Discord IDs and character names, their news, letters and quotes, plus events, bounties,
pledges and past issues. Connection keys are stored only as fingerprints, so a copy of the file can't be used to pose as
anyone. News older than 30 days is deleted each time an issue is published. Issues already posted stay in Discord until
someone deletes them.

## Tests

`python -m unittest` runs the tests, and `python -m tests.sample FOLDER` prints a sample issue.

The parchment, borders and creatures are drawn in code, in `scroll/art.py`. The lettering is Cardo, under the SIL
Open Font License (`scroll/fonts/Cardo-OFL.txt`).
