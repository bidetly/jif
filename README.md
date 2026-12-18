# jif 🚀

A Slack bot that finds you the perfect reaction GIF. The command is `/jif` (it's pronounced JIF), because Slack's own built-in `/gif` always takes priority over app commands.

```
/jif stonks only go up     # private preview: Shuffle until it's right, then Send
/jif --help                # help (also: /jif, /jif help)
```

`/jif <search terms>` shows a preview only you can see, with **Send**, **Shuffle**, **Back** and **Cancel**. Shuffle walks through the top 24 results for your search. Nothing hits the channel until you press Send, and then the GIF is posted with your name on it.

GIFs come from [KLIPY](https://klipy.com) (Tenor's API shut down in June 2026). Search results are cached for an hour, so shuffling doesn't burn API calls: a KLIPY test key allows 100 searches an hour, and you can request a production key in the KLIPY Partner Panel if that ever runs out.

It runs in **Socket Mode** like [stonks](https://github.com/bidetly/stonks) and [emojify](https://github.com/bidetly/emojify): no public URL, no open ports.

The app icon is [`assets/gif-avatar.png`](assets/gif-avatar.png): upload it under **Basic Information → Display Information**.

## Setup

### 1. Slack app
1. <https://api.slack.com/apps> → **Create New App** → **From a manifest**, pick the workspace, paste [`slack-manifest.yaml`](slack-manifest.yaml).
2. **Basic Information** → **App-Level Tokens** → **Generate Token and Scopes**, add `connections:write`. Copy the `xapp-...` token.
3. **Install App** → install. Copy the **Bot User OAuth Token** (`xoxb-...`).

### 2. KLIPY key
Sign in at <https://partner.klipy.com>, open **API Keys**, create a platform and copy its key.

### 3. Run it
```sh
cp .env.example .env    # fill in the three values
docker compose up -d --build
docker compose logs -f  # "jif v1.1.1 (commit …)" then "starting jif in Socket Mode"
```

### With Arcane (git sync)
Same as stonks: GitOps sync on `https://github.com/bidetly/jif`, branch `main`, compose path `compose.yml`, **directory mode**. Put `SLACK_BOT_TOKEN`, `SLACK_APP_TOKEN` and `KLIPY_API_KEY` in the project's `.env`, then **Build & Deploy**.

### Without Docker
```sh
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
set -a; . ./.env; set +a
.venv/bin/python -m gifbot
```

## Config

| Variable | Default | |
|---|---|---|
| `SLACK_BOT_TOKEN` | required | `xoxb-...` |
| `SLACK_APP_TOKEN` | required | `xapp-...` with `connections:write` |
| `KLIPY_API_KEY` | required | from the KLIPY Partner Panel |
| `GIF_RATING` | `pg-13` | `g`, `pg`, `pg-13` or `r` |
| `GIF_LOCALE` | `en_US` | |
| `GIF_RESULTS` | `24` | results per search to shuffle through (8–50) |
| `GIF_COMMAND` | `/jif` | if you rename the slash command |
| `LOG_LEVEL` | `INFO` | |

## Tests
```sh
.venv/bin/pytest
```

## Layout
- `gifbot/app.py`: Bolt app: slash command, picker buttons, Socket Mode entrypoint
- `gifbot/klipy.py`: KLIPY search client and result cache
- `gifbot/version.py`: git commit lookup for the startup log

## Versioning
The version lives in `gifbot/__init__.py` (semver). At startup the bot logs it with the git commit it was built from, e.g. `jif v1.1.1 (commit 34f73bb8456f)`. `/jif help` shows the version too.
