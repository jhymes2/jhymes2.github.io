# browser_main.py
# PyScript demo of the receipt printer — runs in the browser.
# Album lookup uses the live Spotify API (Client Credentials flow),
# mirroring spodify_fetch.py without the spotipy library.

import asyncio
import base64
import time
import urllib.parse
from datetime import date

from pyodide.http import pyfetch
from pyscript import document
from pyscript.ffi import create_proxy

W = 32  # thermal printer width

# ── DOM setup ──────────────────────────────────────────────────

_out    = document.getElementById("pyOutput")
_inp    = document.getElementById("pyInput")
_status = document.getElementById("pyStatus")
_queue  = asyncio.Queue()


def _write(text="", cls=""):
    for raw in str(text).split("\n"):
        div = document.createElement("div")
        div.textContent = raw if raw else " "
        if cls:
            div.className = cls
        _out.appendChild(div)
    _out.scrollTop = _out.scrollHeight


def _on_keydown(ev):
    if ev.key == "Enter":
        val = _inp.value
        _inp.value = ""
        _write("  " + val, cls="line--echo")
        _queue.put_nowait(val)


_inp.addEventListener("keydown", create_proxy(_on_keydown))


async def _ask(prompt=""):
    if prompt:
        _write(prompt, cls="line--prompt")
    return await _queue.get()


# ── Receipt formatting (ported from receipt_builder.py) ─────────

def _div(char="="):
    return char * W


def _wrap(text, width=W):
    if not text:
        return [""]
    words = text.split()
    lines, cur = [], ""
    for w in words:
        if not cur:
            cur = w
        elif len(cur) + 1 + len(w) <= width:
            cur += " " + w
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    return lines


def _r(s):
    _write(s, cls="line--receipt")


def _meta_row(label, value):
    col = 12
    pfx = f" {label:<{col - 1}}"
    ind = " " * len(pfx)
    for i, seg in enumerate(_wrap(value or "", W - len(pfx))):
        _r(f"{pfx if i == 0 else ind}{seg}")


# ── Duration helpers (ported from spodify_fetch.py) ─────────────

def _ms_to_mss(ms):
    s = ms // 1000
    return f"{s // 60}:{s % 60:02d}"


def _ms_to_total(ms):
    s = ms // 1000
    h = s // 3600
    m = (s % 3600) // 60
    sec = s % 60
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"


# ── Spotify API (Client Credentials — mirrors spodify_fetch.py) ──

_SPOTIFY_ID     = "e0a067c3b3d348778210d8cfaf339291"
_SPOTIFY_SECRET = "e83ba18f9bda4cf6913af8a0e9212b04"
_LASTFM_KEY     = "1f0cb1e8b45e19fe894ceaa59fd67200"

_token      = None
_token_exp  = 0


async def _spotify_token():
    global _token, _token_exp
    if _token and time.time() < _token_exp:
        return _token
    creds   = base64.b64encode(f"{_SPOTIFY_ID}:{_SPOTIFY_SECRET}".encode()).decode()
    resp    = await pyfetch(
        "https://accounts.spotify.com/api/token",
        method="POST",
        headers={
            "Authorization": f"Basic {creds}",
            "Content-Type":  "application/x-www-form-urlencoded",
        },
        body="grant_type=client_credentials",
    )
    data        = await resp.json()
    _token      = data["access_token"]
    _token_exp  = time.time() + data.get("expires_in", 3600) - 60
    return _token


async def _spotify_get(path):
    tok  = await _spotify_token()
    resp = await pyfetch(
        f"https://api.spotify.com/v1{path}",
        headers={"Authorization": f"Bearer {tok}"},
    )
    return await resp.json()


async def search_album(query):
    """Mirror of spodify_fetch.search_album()"""
    params = urllib.parse.urlencode({"q": query, "type": "album", "limit": 10})
    data   = await _spotify_get(f"/search?{params}")
    items  = data.get("albums", {}).get("items", [])
    return [
        {
            "id":     item["id"],
            "name":   item["name"],
            "artist": item["artists"][0]["name"] if item["artists"] else "Unknown",
            "year":   item.get("release_date", "")[:4],
        }
        for item in items
    ]


async def get_album_data(album_id):
    """Mirror of spodify_fetch.get_album_data() — also fetches Last.fm metadata."""
    album  = await _spotify_get(f"/albums/{album_id}")
    artist = album["artists"][0]["name"] if album["artists"] else "Unknown"
    name   = album["name"]
    year   = album.get("release_date", "")[:4]

    # Last.fm for genres + play count (gracefully skipped on failure)
    genres, popularity = [], None
    try:
        params = urllib.parse.urlencode({
            "method":      "album.getInfo",
            "api_key":     _LASTFM_KEY,
            "artist":      artist,
            "album":       name,
            "format":      "json",
            "autocorrect": 1,
        })
        lfm  = await pyfetch(f"https://ws.audioscrobbler.com/2.0/?{params}")
        info = (await lfm.json()).get("album", {})
        genres     = [t["name"] for t in info.get("tags", {}).get("tag", [])[:3]]
        playcount  = info.get("playcount")
        popularity = int(playcount) if playcount else None
    except Exception:
        pass

    tracks, total_ms = [], 0
    for item in album["tracks"]["items"]:
        ms = item.get("duration_ms", 0)
        total_ms += ms
        tracks.append({
            "number":   item["track_number"],
            "title":    item["name"],
            "duration": _ms_to_mss(ms),
        })

    return {
        "artist":         artist,
        "album":          name,
        "year":           year,
        "genres":         genres,
        "popularity":     popularity,
        "tracks":         tracks,
        "total_duration": _ms_to_total(total_ms),
    }


# ── Receipt preview (mirrors receipt_builder.preview_receipt) ───

def preview_receipt(album_data, fav, rating, notes):
    _write()
    _r(_div())
    for seg in _wrap(album_data["album"]):
        _r(seg.center(W))
    for seg in _wrap(f"{album_data['artist']} ({album_data['year']})"):
        _r(seg.center(W))
    if album_data.get("genres"):
        for seg in _wrap(" / ".join(album_data["genres"])):
            _r(seg.center(W))
    if album_data.get("popularity") is not None:
        _r(f"{album_data['popularity']:,} plays".center(W))
    _r(_div())

    for t in album_data["tracks"]:
        dur  = t["duration"]
        mark = "*" if t["title"] == fav else " "
        pfx  = f" {t['number']:2d}. {mark}"
        ind  = " " * len(pfx)
        segs = _wrap(t["title"], W - len(pfx) - 1 - len(dur))
        for i, seg in enumerate(segs):
            p = pfx if i == 0 else ind
            if i == len(segs) - 1:
                pad = W - len(p) - len(seg) - len(dur)
                _r(f"{p}{seg}{' ' * pad}{dur}")
            else:
                _r(f"{p}{seg}")

    _r(_div())
    total = album_data["total_duration"]
    _r(f" Total{' ' * (W - len('Total') - len(total) - 2)}{total}")
    _r(_div())

    today = date.today()
    _meta_row("Date:",   f"{today.month}.{today.day}.{today.year}")
    _meta_row("Rating:", rating)
    _meta_row("Fav:",    fav)
    if notes.strip():
        _write()
        for seg in _wrap(notes):
            _r(seg)
    _r(_div())
    _write()


# ── Mode: Album ─────────────────────────────────────────────────

async def album_mode():
    _write()
    query = (await _ask("Search album: ")).strip()
    if not query:
        return

    _write("  Searching Spotify...", cls="line--dim")
    try:
        candidates = await search_album(query)
    except Exception as e:
        _write(f"  Spotify error: {e}", cls="line--dim")
        return

    if not candidates:
        _write(f'  No results for "{query}".', cls="line--dim")
        return

    if len(candidates) == 1:
        chosen = candidates[0]
        _write(
            f"  Found: {chosen['name']} — {chosen['artist']} ({chosen['year']})",
            cls="line--dim",
        )
    else:
        _write("  Results:", cls="line--dim")
        for i, a in enumerate(candidates, 1):
            _write(f"    {i}.  {a['name']} — {a['artist']} ({a['year']})", cls="line--dim")
        raw = await _ask("  Pick (number): ")
        try:
            chosen = candidates[int(raw.strip()) - 1]
        except (ValueError, IndexError):
            _write("  Invalid selection.", cls="line--dim")
            return

    _write(f"  Fetching tracks for '{chosen['name']}'...", cls="line--dim")
    try:
        album_data = await get_album_data(chosen["id"])
    except Exception as e:
        _write(f"  Spotify error: {e}", cls="line--dim")
        return

    rating  = await _ask("  Rating (x/10): ")
    fav_raw = await _ask("  Fav track # (e.g. 3 7): ")
    notes   = await _ask("  Notes: ")

    track_map  = {t["number"]: t["title"] for t in album_data["tracks"]}
    fav_titles = [
        track_map[int(tok)]
        for tok in fav_raw.split()
        if tok.isdigit() and int(tok) in track_map
    ]
    fav = fav_titles[0] if fav_titles else ""

    preview_receipt(album_data, fav, rating, notes)


# ── Mode: Poem ──────────────────────────────────────────────────

async def poem_mode():
    _write()
    title = await _ask("  Title: ")
    _write("  Enter poem line by line — blank line to finish:", cls="line--dim")
    poem_lines = []
    while True:
        ln = await _ask("")
        if not ln.strip():
            break
        poem_lines.append(ln)

    _write()
    _r(_div())
    _r("BROADSIDE".center(W))
    _r(_div())
    _r(title.upper().center(W))
    _r(_div("-"))
    for pl in poem_lines:
        for seg in _wrap(pl):
            _r(seg)
    _r(_div("-"))
    _r("— fin —".center(W))
    _r(_div())
    _write()


# ── Mode: Typewriter ────────────────────────────────────────────

async def typewriter_mode():
    _write()
    _write("  Type — each line feeds straight out. Type EXIT to stop.", cls="line--dim")
    _r(_div())
    while True:
        ln = await _ask("")
        if ln.strip().upper() == "EXIT":
            _r("[ session ended ]".center(W))
            _r(_div())
            _write()
            break
        for seg in _wrap(ln):
            _r(f"  {seg}")


# ── Mode: Dictionary ────────────────────────────────────────────

async def dictionary_mode():
    _write()
    word = (await _ask("  Look up: ")).strip()
    if not word:
        return

    _write("  Fetching...", cls="line--dim")
    try:
        resp = await pyfetch(f"https://api.dictionaryapi.dev/api/v2/entries/en/{word}")
        if resp.status != 200:
            raise ValueError(f"HTTP {resp.status}")
        data  = await resp.json()
        entry = data[0]
        phonetic = entry.get("phonetic", "")
        defs = []
        for m in entry.get("meanings", [])[:2]:
            pos = m.get("partOfSpeech", "")
            for d in m.get("definitions", [])[:2]:
                defs.append((pos, d.get("definition", "")))
    except Exception as e:
        _write(f"  Could not fetch: {e}", cls="line--dim")
        return

    _write()
    _r(_div())
    _r("DEFINITION".center(W))
    _r(_div())
    _r(word.upper())
    if phonetic:
        _r(phonetic)
    _r(_div("-"))
    for pos, defn in defs:
        _r(f" {pos}.")
        for seg in _wrap(defn, W - 2):
            _r(f"  {seg}")
    _r(_div())
    _write()


# ── Main loop ───────────────────────────────────────────────────

MODES = {
    "1": album_mode,
    "2": poem_mode,
    "3": typewriter_mode,
    "4": dictionary_mode,
}


async def main():
    _inp.disabled = False
    _inp.placeholder = "type here…"
    _inp.focus()
    _status.textContent = "Ready"
    _status.className = "py-terminal__status"

    _write()
    _r(_div())
    _r("RECEIPT PRINTER".center(W))
    _r("jonah hymes  2026".center(W))
    _r(_div())
    _write("  Spotify → serial → thermal printer.", cls="line--dim")
    _write("  This is the browser demo.", cls="line--dim")

    while True:
        _write()
        _write("  Select a mode:", cls="line--prompt")
        _write("    1  Album review", cls="line--dim")
        _write("    2  Poem / broadside", cls="line--dim")
        _write("    3  Typewriter", cls="line--dim")
        _write("    4  Dictionary lookup", cls="line--dim")
        _write("    q  Quit", cls="line--dim")
        _write()
        choice = (await _ask("  > ")).strip().lower()

        if choice == "q":
            _write()
            _r(_div())
            _r("goodbye.".center(W))
            _r(_div())
            _inp.disabled = True
            _status.textContent = "Session ended"
            break
        elif choice in MODES:
            await MODES[choice]()
        else:
            _write("  Invalid choice.", cls="line--dim")


asyncio.ensure_future(main())
