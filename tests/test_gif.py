import json

import httpx
import pytest

from gifbot.app import NEXT, PREV, SEND, parse_state, picker_blocks, posted_blocks
from gifbot.klipy import Klipy, KlipyError, normalize_query, parse_gif


def item(slug="dancing-cat", title="Dancing Cat", sizes=("hd", "md", "sm", "xs")):
    return {
        "id": 123,
        "slug": slug,
        "title": title,
        "type": "gif",
        "file": {
            s: {
                "gif": {"url": f"https://static.klipy.com/{slug}/{s}.gif", "width": 200, "height": 150, "size": 1},
                "webp": {"url": f"https://static.klipy.com/{slug}/{s}.webp"},
            }
            for s in sizes
        },
    }


def client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def ok(items):
    return httpx.Response(200, json={"result": True, "data": {"data": items, "current_page": 1,
                                                                "per_page": 24, "has_next": False}})


def test_parse_gif_picks_sizes():
    g = parse_gif(item())
    assert g.url.endswith("/md.gif")
    assert g.preview_url.endswith("/sm.gif")
    assert g.page_url == "https://klipy.com/gifs/dancing-cat"
    assert (g.width, g.height) == (200, 150)


def test_parse_gif_falls_back_and_skips_ads():
    assert parse_gif(item(sizes=("hd",))).url.endswith("/hd.gif")
    assert parse_gif({"type": "ad", "file": item()["file"]}) is None
    assert parse_gif({"title": "x", "file": {}}) is None
    flat = parse_gif({"slug": "a", "files": {"gif": {"url": "https://x/a.gif"}}})
    assert flat.url == "https://x/a.gif"


def test_normalize_query():
    assert normalize_query("  Stonks   ONLY go UP ") == "stonks only go up"
    assert len(normalize_query("x" * 100)) == 50


def test_search_builds_request_and_caches():
    seen = []

    def handler(req: httpx.Request):
        seen.append(req)
        return ok([item("a"), {"type": "ad"}, item("b")])

    k = Klipy("KEY123", http=client(handler))
    gifs = k.search("Diamond Hands")
    assert [g.id for g in gifs] == ["a", "b"]
    assert k.search("diamond   hands") is gifs  # cached
    assert len(seen) == 1
    url = seen[0].url
    assert url.path == "/api/v1/KEY123/gifs/search"
    assert url.params["q"] == "diamond hands"
    assert url.params["rating"] == "pg-13"


@pytest.mark.parametrize("status,words", [(401, "API key"), (404, "API key"), (429, "too much"), (500, "HTTP 500")])
def test_search_errors(status, words):
    k = Klipy("K", http=client(lambda r: httpx.Response(status, text="nope")))
    with pytest.raises(KlipyError, match=words):
        k.search("x")


def test_search_network_error():
    def boom(req):
        raise httpx.ConnectError("down")

    with pytest.raises(KlipyError, match="reach"):
        Klipy("K", http=client(boom)).search("x")


def test_picker_buttons_and_state():
    gifs = [parse_gif(item(s)) for s in "abc"]
    blocks = picker_blocks("yolo", gifs, 0)
    assert blocks[0]["image_url"].endswith("a/sm.gif")
    assert "1 of 3" in blocks[1]["elements"][0]["text"]
    buttons = {b["action_id"]: b for b in blocks[2]["elements"]}
    assert set(buttons) == {SEND, NEXT, "gif_cancel"}  # no Back on the first one
    assert parse_state(buttons[SEND]["value"]) == ("yolo", 0)
    assert parse_state(buttons[NEXT]["value"]) == ("yolo", 1)

    blocks = picker_blocks("yolo", gifs, 3)  # wraps around
    assert "1 of 3" in blocks[1]["elements"][0]["text"]

    blocks = picker_blocks("yolo", gifs, 2)
    buttons = {b["action_id"]: b for b in blocks[2]["elements"]}
    assert parse_state(buttons[PREV]["value"]) == ("yolo", 1)
    for b in buttons.values():
        assert len(b["value"]) <= 2000


def test_parse_state_garbage():
    assert parse_state("not json") == ("", 0)
    assert parse_state(json.dumps({"q": "A  B", "i": "2"})) == ("a b", 2)


def test_posted_blocks():
    g = parse_gif(item())
    blocks = posted_blocks("cat <3", g, "U1")
    assert blocks[0]["image_url"].endswith("md.gif")
    assert blocks[0]["title"]["text"] == "cat <3"  # search text only in the title
    footer = blocks[1]["elements"][0]["text"]
    assert footer == "<@U1> · Powered by <https://klipy.com|KLIPY>"


def test_github_sha_fallback(monkeypatch):
    import io

    from gifbot import version

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    seen = []

    def fake(req, timeout):
        seen.append(req.full_url)
        return Resp(json.dumps({"sha": "feed1234"}).encode())

    monkeypatch.setattr(version.urllib.request, "urlopen", fake)
    assert version.github_sha() == "feed1234"
    assert seen == ["https://api.github.com/repos/bidetly/jif/commits/main"]

    def boom(req, timeout):
        raise OSError("offline")

    monkeypatch.setattr(version.urllib.request, "urlopen", boom)
    assert version.github_sha() is None


def test_help_text():
    from gifbot.app import HELP_WORDS, help_text

    text = help_text("/jif", 50, "r")
    assert "`/jif <search terms>`" in text and "`/jif --help`" in text
    assert "top 50 results" in text and "rated r" in text
    assert {"", "help", "--help", "-h"} <= set(HELP_WORDS)
