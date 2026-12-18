"""Slack app: /jif <search terms> over Socket Mode.

Not /gif: Slack has a built-in /gif that always wins over app commands.

The command shows a private preview with Send / Shuffle / Back / Cancel
buttons. Nothing is posted to the channel until you press Send.
"""

from __future__ import annotations

import json
import logging
import os
import sys

from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

from . import __version__
from .klipy import Gif, Klipy, KlipyError, normalize_query
from .version import git_sha

log = logging.getLogger("gifbot")

SEND, NEXT, PREV, CANCEL = "gif_send", "gif_next", "gif_prev", "gif_cancel"
POWERED_BY = "Powered by KLIPY"
DEFAULT_COMMAND = "/jif"

HELP_WORDS = ("", "help", "--help", "-h", "?")


def help_text(command: str, results: int = 24, rating: str = "pg-13") -> str:
    return (
        f"*{command}* finds a GIF and lets you pick it before anyone sees it.\n"
        f"• `{command} <search terms>`, e.g. `{command} stonks only go up`\n"
        f"• `{command} --help` shows this\n"
        "You get a preview only you can see:\n"
        f"• *Shuffle* / *Back* step through the top {results} results\n"
        "• *Send* posts it to the channel with your name on it\n"
        "• *Cancel* throws it away\n"
        f"_jif v{__version__} · rated {rating} · {POWERED_BY}_"
    )


def state(q: str, i: int) -> str:
    return json.dumps({"q": q, "i": i}, separators=(",", ":"))


def parse_state(value: str) -> tuple[str, int]:
    try:
        d = json.loads(value or "{}")
        return normalize_query(str(d.get("q") or "")), int(d.get("i") or 0)
    except (ValueError, TypeError):
        return "", 0


def picker_blocks(q: str, gifs: list[Gif], i: int, command: str = DEFAULT_COMMAND) -> list[dict]:
    i %= len(gifs)
    g = gifs[i]
    buttons = [
        {"type": "button", "action_id": SEND, "style": "primary",
         "text": {"type": "plain_text", "text": "Send"}, "value": state(q, i)},
        {"type": "button", "action_id": NEXT,
         "text": {"type": "plain_text", "text": "Shuffle"}, "value": state(q, i + 1)},
    ]
    if i > 0:
        buttons.append({"type": "button", "action_id": PREV,
                        "text": {"type": "plain_text", "text": "Back"}, "value": state(q, i - 1)})
    buttons.append({"type": "button", "action_id": CANCEL,
                    "text": {"type": "plain_text", "text": "Cancel"}, "value": state(q, i)})
    return [
        {"type": "image", "image_url": g.preview_url, "alt_text": g.title[:2000],
         "title": {"type": "plain_text", "text": f"{command} {q}"[:2000]}},
        {"type": "context", "elements": [{"type": "mrkdwn",
         "text": f"{i + 1} of {len(gifs)} · <{g.page_url}|{_esc(g.title)}> · {POWERED_BY}"}]},
        {"type": "actions", "block_id": "gif_picker", "elements": buttons},
    ]


def posted_blocks(q: str, g: Gif, user_id: str, command: str = DEFAULT_COMMAND) -> list[dict]:
    return [
        {"type": "image", "image_url": g.url, "alt_text": g.title[:2000],
         "title": {"type": "plain_text", "text": q[:2000]}},
        {"type": "context", "elements": [{"type": "mrkdwn",
         "text": f"<@{user_id}> · {command} {_esc(q)} · {POWERED_BY}"}]},
    ]


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def create_app(klipy: Klipy, command: str = DEFAULT_COMMAND, token: str | None = None) -> App:
    app = App(token=token or os.environ["SLACK_BOT_TOKEN"])
    name = command  # the handler below gets Slack's payload as `command`

    def results(q: str) -> list[Gif] | str:
        """The GIFs for q, or a message to show instead."""
        try:
            gifs = klipy.search(q)
        except KlipyError as e:
            return f":warning: {e}"
        except Exception:
            log.exception("search %r crashed", q)
            return ":warning: something broke, check the bot's logs"
        return gifs or f":shrug: no GIFs found for `{_esc(q)}`, try other words"

    @app.command(command)
    def gif_command(ack, command, respond):
        q = normalize_query(command.get("text") or "")
        if q in HELP_WORDS:
            ack(text=help_text(name, klipy.limit, klipy.rating))
            return
        ack()
        found = results(q)
        if isinstance(found, str):
            respond(text=found, response_type="ephemeral")
            return
        respond(text=f"{name} {q}", blocks=picker_blocks(q, found, 0, name), response_type="ephemeral")

    def show(ack, body, respond):
        ack()
        q, i = parse_state(body["actions"][0].get("value"))
        found = results(q)
        if isinstance(found, str):
            respond(text=found, replace_original=True)
            return
        respond(text=f"{name} {q}", blocks=picker_blocks(q, found, i, name), replace_original=True)

    app.action(NEXT)(show)
    app.action(PREV)(show)

    @app.action(CANCEL)
    def cancel(ack, respond):
        ack()
        respond(delete_original=True)

    @app.action(SEND)
    def send(ack, body, respond, client):
        ack()
        user = body["user"]["id"]
        q, i = parse_state(body["actions"][0].get("value"))
        found = results(q)
        if isinstance(found, str):
            respond(text=found, replace_original=True)
            return
        g = found[i % len(found)]
        blocks = posted_blocks(q, g, user, name)
        text = f"<@{user}>: {name} {q}"
        try:
            respond(delete_original=True)
            respond(text=text, blocks=blocks, response_type="in_channel", replace_original=False)
        except Exception as e:
            # response_url expires after 30 minutes; post directly instead.
            log.info("response_url failed (%s), posting with chat.postMessage", e)
            try:
                client.chat_postMessage(channel=body["channel"]["id"], text=text, blocks=blocks)
            except SlackApiError as e2:
                log.warning("chat.postMessage failed: %s", e2.response.get("error"))
                return
        log.info("%s sent %r #%d (%s)", user, q, i % len(found) + 1, g.id)

    return app


def main() -> None:
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    # httpx logs every request URL at INFO, and KLIPY puts the API key in the URL.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    log.info("jif v%s (commit %s)", __version__, git_sha())
    required = ("SLACK_BOT_TOKEN", "SLACK_APP_TOKEN", "KLIPY_API_KEY")
    missing = [k for k in required if not os.environ.get(k)]
    if missing:
        log.error("missing environment variables: %s", ", ".join(missing))
        sys.exit(f"missing environment variables: {', '.join(missing)}")

    bot_token = os.environ["SLACK_BOT_TOKEN"]
    try:
        team = WebClient(token=bot_token).auth_test()
    except SlackApiError as e:
        log.error("SLACK_BOT_TOKEN was rejected: %s", e.response.get("error"))
        sys.exit("SLACK_BOT_TOKEN was rejected")
    except Exception as e:  # network down etc.; Docker restarts us
        log.error("couldn't reach Slack: %s", e)
        sys.exit("couldn't reach Slack")
    log.info("workspace %s (%s)", team.get("team"), team.get("url"))

    klipy = Klipy(
        os.environ["KLIPY_API_KEY"],
        rating=os.environ.get("GIF_RATING", "pg-13").lower(),
        locale=os.environ.get("GIF_LOCALE", "en_US"),
        limit=int(os.environ.get("GIF_RESULTS", "24")),
    )
    log.info("KLIPY rating %s, %d results per search", klipy.rating, klipy.limit)
    app = create_app(klipy, command=os.environ.get("GIF_COMMAND", DEFAULT_COMMAND), token=bot_token)
    log.info("starting jif in Socket Mode 🚀")
    SocketModeHandler(app, os.environ["SLACK_APP_TOKEN"]).start()


if __name__ == "__main__":
    main()
