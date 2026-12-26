#!/bin/bash
# Installs or updates the clan bot with Docker. Made for Unraid, and works on most Linux servers.
# Run it again at any time to update the bot or change an answer. Your data is kept.
set -euo pipefail

SOURCE="${SOURCE:-https://codeload.github.com/Hizumi-Senpai/clan-clubhouse-bot/tar.gz/refs/heads/main}"
if [ -z "${FOLDER:-}" ]; then
  if [ -d /mnt/user/appdata ]; then FOLDER=/mnt/user/appdata/clan-scroll; else FOLDER="$HOME/clan-scroll"; fi
fi
PORT="${PORT:-8095}"

stop() { echo; echo "Stopped: $1" >&2; exit 1; }
for tool in docker curl tar base64; do command -v "$tool" >/dev/null || stop "$tool isn't installed."; done
docker info >/dev/null 2>&1 || stop "Docker isn't running, or this user can't use it."

mkdir -p "$FOLDER/data"
umask 077

# Answers from last time
saved() { [ ! -f "$FOLDER/$1" ] || sed -n "s/^$2=//p" "$FOLDER/$1" | tail -n 1; }
# ask NAME "Question" "current or suggested answer"
ask() {
  local answer
  read -r -p "$2${3:+ [$3]}: " answer || stop "I need to be run from a terminal."
  printf -v "$1" '%s' "${answer:-$3}"
}
# The same, for private values: nothing shows as you paste
ask_private() {
  local answer
  read -r -s -p "$2${3:+ [press Enter to keep the saved one]}: " answer || stop "I need to be run from a terminal."
  echo
  answer="${answer//[[:space:]]/}"
  printf -v "$1" '%s' "${answer:-$3}"
}

echo "Setting up in $FOLDER"
echo
CLAN_NAME="${CLAN_NAME:-$(saved .env CLAN_NAME)}"
[ -n "$CLAN_NAME" ] || ask CLAN_NAME "Clan name" ""
COMMAND="${COMMAND:-$(saved .env COMMAND)}"
[ -n "$COMMAND" ] || ask COMMAND "Discord command, without the slash" "clan"
[[ "$COMMAND" =~ ^[a-z0-9_-]{1,32}$ ]] || stop "The command can only use small letters, numbers, - and _."
MOTTO="${MOTTO:-$(saved .env MOTTO)}"

while true; do
  ask_private DISCORD_TOKEN "Bot token (nothing shows as you paste)" "$(saved .env DISCORD_TOKEN)"
  [ -n "$DISCORD_TOKEN" ] || { echo "The bot can't start without it."; continue; }
  # The token goes in through a pipe, so it never shows in the list of running programs
  status=$(printf 'header = "Authorization: Bot %s"\n' "$DISCORD_TOKEN" |
    curl -s -o /dev/null -w '%{http_code}' -K - https://discord.com/api/v10/users/@me || true)
  case "$status" in
    200) echo "Discord accepted the token."; break ;;
    401) echo "Discord didn't accept that token. Copy it again from the Bot page." ;;
    *) stop "Couldn't reach Discord to check the token (answer: ${status:-none})." ;;
  esac
done
# The first part of every bot token is the application's public id
part="${DISCORD_TOKEN%%.*}"
while [ $((${#part} % 4)) -ne 0 ]; do part="$part="; done
APP_ID=$(printf '%s' "$part" | tr '_-' '/+' | base64 -d 2>/dev/null || true)
[[ "$APP_ID" =~ ^[0-9]{15,22}$ ]] || stop "That token doesn't look right. Copy it again from the Bot page."

echo
echo "The web address lets members join from the plugin. No address yet? Press Enter to skip it for now."
ask PUBLIC_URL "Web address, such as https://clan.example.com" "${PUBLIC_URL:-$(saved .env PUBLIC_URL)}"
PUBLIC_URL="${PUBLIC_URL%/}"
DISCORD_CLIENT_SECRET=""
TUNNEL_TOKEN=""
if [ -n "$PUBLIC_URL" ]; then
  [[ "$PUBLIC_URL" == https://* ]] || PUBLIC_URL="https://${PUBLIC_URL#http://}"
  [[ "$PUBLIC_URL" =~ ^https://[A-Za-z0-9.-]+\.[A-Za-z]{2,}$ ]] || stop "That address doesn't look right: $PUBLIC_URL"
  ask_private DISCORD_CLIENT_SECRET "Client secret, from the OAuth2 page" "$(saved .env DISCORD_CLIENT_SECRET)"
  [ -n "$DISCORD_CLIENT_SECRET" ] || stop "Members can't join without the client secret."
  echo "If you already run a tunnel or proxy, press Enter here and point it at this server, port $PORT."
  ask_private TUNNEL_TOKEN "Cloudflare tunnel token" "$(saved tunnel.env TUNNEL_TOKEN)"
fi

cat > "$FOLDER/.env" <<END
CLAN_NAME=$CLAN_NAME
COMMAND=$COMMAND
MOTTO=$MOTTO
DISCORD_TOKEN=$DISCORD_TOKEN
DISCORD_CLIENT_SECRET=$DISCORD_CLIENT_SECRET
PUBLIC_URL=$PUBLIC_URL
END
echo "TUNNEL_TOKEN=$TUNNEL_TOKEN" > "$FOLDER/tunnel.env"

echo
echo "Downloading and building the bot. The first time takes a few minutes."
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
curl -fsSL "$SOURCE" | tar -xz -C "$work" --strip-components=1 || stop "Couldn't download the bot."
chmod -R a+rX "$work"
docker build -q -t clan-scroll "$work" >/dev/null || stop "The bot didn't build. The reason is above."

# With its own tunnel, the bot is only reachable from this server. Otherwise your proxy has to be able to reach it.
listen="0.0.0.0"
[ -z "$TUNNEL_TOKEN" ] || listen="127.0.0.1"
user=()
if [ "$(id -u)" = 0 ]; then chown 99:100 "$FOLDER/data"; else user=(--user "$(id -u):$(id -g)"); fi
chmod 700 "$FOLDER/data"
docker rm -f clan-scroll >/dev/null 2>&1 || true
docker rm -f clan-tunnel >/dev/null 2>&1 || true
docker run -d --name clan-scroll --restart always ${user[@]+"${user[@]}"} --env-file "$FOLDER/.env" -p "$listen:$PORT:8080" \
  -v "$FOLDER/data:/data" clan-scroll >/dev/null || stop "The bot couldn't start. The reason is above."
if [ -n "$TUNNEL_TOKEN" ]; then
  docker run -d --name clan-tunnel --restart always --env-file "$FOLDER/tunnel.env" --network host \
    cloudflare/cloudflared:latest tunnel run >/dev/null || stop "The tunnel couldn't start. The reason is above."
fi

printf "Waiting for the bot to sign in"
signed_in=""
for _ in $(seq 30); do
  if docker logs clan-scroll 2>&1 | grep -q "Signed in as"; then signed_in=yes; break; fi
  printf "."
  sleep "${PAUSE:-2}"
done
echo
if [ -z "$signed_in" ]; then
  docker logs --tail 15 clan-scroll 2>&1 || true
  stop "The bot hasn't signed in. Its last messages are above."
fi

echo
echo "The bot is running."
echo
echo "1. Invite it, if you haven't yet. This link has every permission filled in:"
# View, send, attach, history, polls, create and manage events, manage channels and manage roles
echo "   https://discord.com/oauth2/authorize?client_id=$APP_ID&scope=bot+applications.commands&permissions=580550997937168"
echo "2. In Discord, run /$COMMAND setup and leave every box empty. It makes its own channels."
if [ -n "$PUBLIC_URL" ]; then
  echo "3. Add this redirect, then save:  $PUBLIC_URL/callback"
  echo "   https://discord.com/developers/applications/$APP_ID/oauth2"
  if [ -n "$TUNNEL_TOKEN" ]; then
    echo "4. In your Cloudflare tunnel, add a published application:"
    echo "   ${PUBLIC_URL#https://}  ->  http://localhost:$PORT"
  else
    echo "4. Point ${PUBLIC_URL#https://} at http://THIS-SERVER:$PORT in your tunnel or proxy."
  fi
  echo "5. Check that $PUBLIC_URL/health says ok."
else
  echo
  echo "Members can't join from the plugin until there's a web address. Run this again when you have one."
fi
