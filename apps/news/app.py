"""News reader (RSS/Atom) for esp-OS.

Shows headlines from RSS feeds on the round AMOLED screen. Tap an article
to read its text. Add feeds in two ways:

1. Edit settings.json in this app folder:

     {
       "feeds": [
         {"name": "BBC News", "url": "https://feeds.bbci.co.uk/news/rss.xml"},
         "https://hnrss.org/frontpage"
       ],
       "max_articles": 20,
       "timeout_s": 10
     }

   A feed can be an object with "name" and "url", or just a URL string.

2. Use BLE Manager (phone): open the board, then type a feed URL in
   "Feed URL", a short name in "Feed Name", and press ADD FEED.
   DEL FEED removes the feed shown on the screen.

Controls:
  Tap article    - open the article text
  Drag           - scroll the list or the article text
  Tap PREV/NEXT  - change feed
  Tap REFRESH    - download the feed again
  Tap BACK       - go back to the article list
  BOOT short     - refresh (list) or back (article)
  Hold BOOT      - exit to the app list
"""

import time

_here = __file__.replace("\\", "/")
_app_dir = _here[: _here.rfind("/")] if "/" in _here else "."

import hardware as hw  # noqa: E402

hw.SETTINGS_PATH = (_app_dir + "/settings.json") if _app_dir else "settings.json"

DEFAULT_FEEDS = [
    {"name": "BBC News", "url": "https://feeds.bbci.co.uk/news/rss.xml"},
    {"name": "Hacker News", "url": "https://hnrss.org/frontpage"},
    {"name": "NPR News", "url": "https://feeds.npr.org/1001/rss.xml"},
]

DEFAULTS = {
    "feeds": DEFAULT_FEEDS,
    "max_articles": 20,
    "timeout_s": 10,
}

_PAL = hw.palette()
BG = _PAL["bg"]
TEXT = _PAL["text"]
MUTED = _PAL["muted"]
ACCENT = _PAL["accent"]
LINE = _PAL["border"]
WARN = _PAL["danger"]

ROW_TOP = 88
ROW_STEP = 44
ROW_H = 40
VISIBLE = 6

BTN_PREV = (69, 369, 104, 38)
BTN_REFRESH = (181, 369, 104, 38)
BTN_NEXT = (293, 369, 104, 38)
BTN_BACK = (133, 376, 200, 36)

ART_Y = 100
ART_LINE_H = 18
ART_VISIBLE = 14


def _clip(screen, text, max_width):
    text = str(text)
    if screen.text_width(text, 2) <= max_width:
        return text
    if max_width <= screen.text_width("..", 2):
        return ".."
    cut = len(text)
    while cut > 1:
        cut -= 1
        test = text[:cut] + ".."
        if screen.text_width(test, 2) <= max_width:
            return test
    return ".."


def _in_rect(rect, x, y):
    return (rect[0] <= x < rect[0] + rect[2] and
            rect[1] <= y < rect[1] + rect[3])


def _host_name(url):
    text = str(url or "").strip()
    pos = text.find("://")
    if pos >= 0:
        text = text[pos + 3:]
    pos = text.find("/")
    if pos >= 0:
        text = text[:pos]
    low = text.lower()
    if low.startswith("www."):
        text = text[4:]
    return (text or "FEED")[:24]


def _unescape(text):
    s = str(text)
    out = []
    i = 0
    n = len(s)
    while i < n:
        c = s[i]
        if c == "&":
            j = s.find(";", i + 1)
            if j > 0 and j - i <= 10:
                ent = s[i + 1:j]
                rep = None
                if ent == "amp":
                    rep = "&"
                elif ent == "lt":
                    rep = "<"
                elif ent == "gt":
                    rep = ">"
                elif ent == "quot":
                    rep = '"'
                elif ent in ("apos", "#39"):
                    rep = "'"
                elif ent == "nbsp":
                    rep = " "
                elif ent.lower().startswith("#x"):
                    try:
                        rep = chr(int(ent[2:], 16))
                    except Exception:
                        rep = None
                elif ent.startswith("#"):
                    try:
                        rep = chr(int(ent[1:]))
                    except Exception:
                        rep = None
                if rep is not None:
                    out.append(rep)
                    i = j + 1
                    continue
        out.append(c)
        i += 1
    return "".join(out)


def _clean_text(text):
    """Strip CDATA, HTML tags and entities. Return one plain line."""
    s = str(text)
    while "<![CDATA[" in s:
        a = s.find("<![CDATA[")
        b = s.find("]]>", a + 9)
        if b < 0:
            s = s[:a] + s[a + 9:]
            break
        s = s[:a] + s[a + 9:b] + s[b + 3:]
    for _ in range(2):
        out = []
        i = 0
        n = len(s)
        while i < n:
            if s[i] == "<":
                j = s.find(">", i + 1)
                if j < 0:
                    break
                out.append(" ")
                i = j + 1
                continue
            out.append(s[i])
            i += 1
        s = _unescape("".join(out))
    return " ".join(s.split())


def _tag_text(block, tag):
    low = block.lower()
    tag = tag.lower()
    start = low.find("<" + tag)
    if start < 0:
        return ""
    end = block.find(">", start)
    if end < 0:
        return ""
    if block[end - 1] == "/":
        return ""
    close = low.find("</" + tag, end + 1)
    if close < 0:
        return ""
    return block[end + 1:close]


def _atom_link(block):
    low = block.lower()
    pos = 0
    while True:
        idx = low.find("<link", pos)
        if idx < 0:
            return ""
        end = block.find(">", idx)
        if end < 0:
            return ""
        seg = block[idx:end]
        low_seg = seg.lower()
        h = low_seg.find("href")
        if h >= 0:
            q = seg.find('"', h)
            if q < 0:
                q = seg.find("'", h)
            if q >= 0:
                quote = seg[q]
                q2 = seg.find(quote, q + 1)
                if q2 > q:
                    return seg[q + 1:q2].strip()
        pos = end + 1


def _blocks(xml, tag, limit=40):
    low = xml.lower()
    open_tag = "<" + tag
    close_tag = "</" + tag + ">"
    out = []
    pos = 0
    while len(out) < limit:
        idx = low.find(open_tag, pos)
        if idx < 0:
            break
        after = idx + len(open_tag)
        nxt = low[after:after + 1]
        if nxt not in (">", " ", "\t", "\r", "\n", "/"):
            pos = after
            continue
        end_open = xml.find(">", idx)
        if end_open < 0:
            break
        if xml[end_open - 1] == "/":
            pos = end_open + 1
            continue
        close = low.find(close_tag, end_open + 1)
        if close < 0:
            break
        out.append(xml[end_open + 1:close])
        pos = close + len(close_tag)
    return out


def _short_date(text):
    s = str(text or "").strip()
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        return s[:10]
    if "," in s:
        return s.split(",", 1)[1].strip()[:12].strip()
    if len(s) > 16:
        return s[:16].strip()
    return s


def parse_feed(xml, max_items=20):
    """Parse RSS or Atom XML text into a list of article dicts."""
    if not xml:
        return []
    xml = str(xml)
    try:
        limit = max(1, min(60, int(max_items)))
    except Exception:
        limit = 20
    items = _blocks(xml, "item", limit)
    if not items:
        items = _blocks(xml, "entry", limit)
    out = []
    for block in items:
        title = _clean_text(_tag_text(block, "title"))
        link = _clean_text(_tag_text(block, "link"))
        if not link.startswith("http"):
            link = _atom_link(block)
        if not link.startswith("http"):
            link = _clean_text(_tag_text(block, "id"))
        if not link.startswith("http"):
            link = ""
        desc = _tag_text(block, "description")
        if not desc:
            desc = _tag_text(block, "summary")
        if not desc:
            desc = _tag_text(block, "content")
        desc = _clean_text(desc)
        date = _tag_text(block, "pubDate")
        if not date:
            date = _tag_text(block, "published")
        if not date:
            date = _tag_text(block, "updated")
        date = _short_date(_clean_text(date))
        if not title and not desc:
            continue
        out.append({
            "title": title or "UNTITLED",
            "link": link,
            "desc": desc,
            "date": date,
        })
    return out


def _load_feeds(settings):
    raw = settings.get("feeds")
    if not isinstance(raw, (list, tuple)):
        raw = []
    feeds = []
    for item in raw:
        url = ""
        name = ""
        if isinstance(item, str):
            url = item.strip()
            name = _host_name(url)
        elif isinstance(item, dict):
            url = str(item.get("url", "") or "").strip()
            name = str(item.get("name", "") or "").strip()
            if not name:
                name = _host_name(url)
        if not (url.startswith("http://") or url.startswith("https://")):
            continue
        feeds.append({"name": name[:24], "url": url})
    return feeds


def _upsert_feed(feeds, name, url):
    """Add or rename a feed in the list. Returns (index, error)."""
    url = str(url or "").strip()
    if not (url.startswith("http://") or url.startswith("https://")):
        return -1, "BAD URL"
    name = str(name or "").strip()[:24]
    if not name:
        name = _host_name(url)
    for i, feed in enumerate(feeds):
        if feed.get("url") == url:
            feed["name"] = name
            return i, None
    feeds.append({"name": name, "url": url})
    return len(feeds) - 1, None


def _delete_feed(feeds, idx):
    try:
        idx = int(idx)
    except Exception:
        return False
    if 0 <= idx < len(feeds):
        feeds.pop(idx)
        return True
    return False


def _article_lines(screen, article):
    desc = str(article.get("desc", "") or "").strip()
    if not desc:
        return []
    return screen.wrap_text(desc, 332, 2)


def draw_list(screen, feeds, feed_idx, articles, scroll, status, warn,
              feed_name=""):
    screen.clear(BG)
    screen.center_text("NEWS", 14, ACCENT, 3)
    if feeds:
        name = feed_name or feeds[feed_idx].get("name", "FEED")
        label = "%d/%d %s" % (feed_idx + 1, len(feeds), str(name).upper())
        screen.center_text(_clip(screen, label, 250), 44, ACCENT, 2)
    else:
        screen.center_text("NO FEEDS", 44, WARN, 2)
    if status:
        screen.center_text(_clip(screen, status, 300), 64,
                           WARN if warn else MUTED, 2)

    if not articles:
        if not feeds:
            screen.center_text("ADD A FEED IN settings.json", 160, MUTED, 2)
            screen.center_text("OR USE BLE MANAGER", 186, MUTED, 2)
        elif status == "LOADING...":
            screen.center_text("LOADING...", 176, ACCENT, 2)
        else:
            screen.center_text("NO ARTICLES", 160, MUTED, 2)
            screen.center_text("TAP REFRESH", 186, MUTED, 2)
    else:
        max_scroll = max(0, len(articles) - VISIBLE)
        if scroll > max_scroll:
            scroll = max_scroll
        if scroll < 0:
            scroll = 0
        for row in range(VISIBLE):
            idx = scroll + row
            if idx >= len(articles):
                break
            art = articles[idx]
            y = ROW_TOP + row * ROW_STEP
            screen.rect(64, y, 338, ROW_H, LINE, 2)
            title = _clip(screen, art.get("title") or "UNTITLED", 316)
            screen.text(title, 76, y + 12, TEXT, None, 2)

    for rect, label in ((BTN_PREV, "PREV"), (BTN_REFRESH, "REFRESH"),
                        (BTN_NEXT, "NEXT")):
        screen.rect(rect[0], rect[1], rect[2], rect[3],
                    ACCENT if label == "REFRESH" else LINE, 2)
        screen.center_text(label, rect[1] + 11,
                           ACCENT if label == "REFRESH" else TEXT, 2,
                           cx=rect[0] + rect[2] // 2)
    screen.center_text("BOOT: REFRESH", 418, MUTED, 2)
    screen.show()


def redraw_list_area(screen, articles, scroll, status, warn):
    """Redraw only the article rows after a scroll."""
    screen.fill_rect(60, ROW_TOP - 2, 346, VISIBLE * ROW_STEP + 6, BG)
    if not articles:
        if status == "LOADING...":
            screen.center_text("LOADING...", 176, ACCENT, 2)
        else:
            screen.center_text("NO ARTICLES", 160, MUTED, 2)
            screen.center_text("TAP REFRESH", 186, MUTED, 2)
    else:
        max_scroll = max(0, len(articles) - VISIBLE)
        if scroll > max_scroll:
            scroll = max_scroll
        if scroll < 0:
            scroll = 0
        for row in range(VISIBLE):
            idx = scroll + row
            if idx >= len(articles):
                break
            art = articles[idx]
            y = ROW_TOP + row * ROW_STEP
            screen.rect(64, y, 338, ROW_H, LINE, 2)
            title = _clip(screen, art.get("title") or "UNTITLED", 316)
            screen.text(title, 76, y + 12, TEXT, None, 2)
    screen.show()


def update_article_body(screen, lines, line_scroll):
    """Redraw only the article text area after a scroll."""
    screen.fill_rect(58, 96, 350, 264, BG)
    if not lines:
        screen.center_text("NO TEXT", 176, MUTED, 2)
    else:
        max_scroll = max(0, len(lines) - ART_VISIBLE)
        if line_scroll > max_scroll:
            line_scroll = max_scroll
        if line_scroll < 0:
            line_scroll = 0
        for i in range(ART_VISIBLE):
            idx = line_scroll + i
            if idx >= len(lines):
                break
            screen.text(lines[idx], 66, ART_Y + i * ART_LINE_H,
                        TEXT, None, 2)
    screen.show()


def draw_article(screen, article, feed_name, lines, line_scroll):
    screen.clear(BG)
    screen.center_text("ARTICLE", 14, ACCENT, 2)
    meta = str(feed_name or "FEED")
    date = str(article.get("date", "") or "")
    if date:
        meta = meta + "  " + date
    screen.center_text(_clip(screen, meta, 240), 38, MUTED, 2)

    title = str(article.get("title") or "UNTITLED")
    tlines = screen.wrap_text(title, 330, 2)
    if len(tlines) > 2:
        tlines = tlines[:2]
        tlines[1] = _clip(screen, tlines[1] + " ..", 330)
    ty = 58
    for tl in tlines:
        screen.center_text(tl, ty, TEXT, 2)
        ty += 18

    if not lines:
        screen.center_text("NO TEXT", 176, MUTED, 2)
    else:
        max_scroll = max(0, len(lines) - ART_VISIBLE)
        if line_scroll > max_scroll:
            line_scroll = max_scroll
        if line_scroll < 0:
            line_scroll = 0
        for i in range(ART_VISIBLE):
            idx = line_scroll + i
            if idx >= len(lines):
                break
            screen.text(lines[idx], 66, ART_Y + i * ART_LINE_H,
                        TEXT, None, 2)

    screen.rect(BTN_BACK[0], BTN_BACK[1], BTN_BACK[2], BTN_BACK[3],
                ACCENT, 2)
    screen.center_text("BACK", BTN_BACK[1] + 10, ACCENT, 2, cx=233)
    screen.center_text("BOOT: BACK", 420, MUTED, 2)
    screen.show()


def setup_ble(bt):
    if bt is None or getattr(bt, "ble", None) is None:
        return False
    try:
        bt.clear_app_controls()
        bt.add_control("feed_name", "text", label="Feed Name", max_bytes=24)
        bt.add_control("feed_url", "text", label="Feed URL", max_bytes=160)
        bt.add_control("add_feed", "button", label="ADD FEED", value=0)
        bt.add_control("del_feed", "button", label="DEL FEED", value=0)
        bt.add_control("refresh", "button", label="REFRESH", value=0)
        bt.add_control("next_feed", "button", label="NEXT FEED", value=0)
        bt.add_control("prev_feed", "button", label="PREV FEED", value=0)
        bt.add_control("news_status", "status", value="READY")
        bt.refresh_controls()
        return True
    except Exception as e:
        print("[news] BLE controls failed:", e)
        return False


def main():
    screen = hw.Screen(auto_refresh=False)
    touch = hw.TouchPad()
    boot = hw.Button()

    settings = hw.load_settings(DEFAULTS)
    feeds = _load_feeds(settings)
    try:
        max_articles = max(5, min(30, int(settings.get("max_articles", 20))))
    except Exception:
        max_articles = 20
    try:
        timeout_s = max(3, min(20, int(settings.get("timeout_s", 10))))
    except Exception:
        timeout_s = 10

    bt = None
    try:
        bt_name = str(getattr(getattr(hw, "config", None),
                              "BLUETOOTH_NAME", "ESP-OS") or "ESP-OS")
        bt = hw.get_bluetooth(bt_name)
        if not setup_ble(bt):
            bt = None
    except Exception as e:
        print("[news] BLE setup failed:", e)
        bt = None

    feed_idx = 0
    cache = {}
    view = "list"
    scroll = 0
    article_idx = 0
    article_lines = []
    article_scroll = 0
    status = ""
    warn = False
    dirty = True
    need_fetch = bool(feeds)
    wifi = None

    def ble_status(text):
        if bt is None:
            return
        try:
            bt.set_control("news_status", str(text)[:60])
        except Exception:
            pass

    def current_feed():
        if feeds and 0 <= feed_idx < len(feeds):
            return feeds[feed_idx]
        return None

    def current_articles():
        feed = current_feed()
        if feed is None:
            return []
        entry = cache.get(feed["url"])
        if entry is None:
            return []
        return entry[0]

    def select_feed(idx):
        nonlocal feed_idx, scroll, status, warn, dirty, need_fetch
        if not feeds:
            return
        feed_idx = idx % len(feeds)
        scroll = 0
        feed = feeds[feed_idx]
        entry = cache.get(feed["url"])
        if entry is None:
            need_fetch = True
        else:
            arts, err = entry
            if err:
                status = err
                warn = True
            else:
                status = "%d ARTICLES" % len(arts)
                warn = False
        dirty = True

    def refresh_current():
        nonlocal need_fetch, dirty
        feed = current_feed()
        if feed is None:
            return
        cache.pop(feed["url"], None)
        need_fetch = True
        dirty = True

    def ensure_wifi():
        nonlocal wifi
        if wifi is None:
            try:
                wifi = hw.WiFi()
            except Exception as e:
                print("[news] wifi init failed:", e)
                wifi = None
                return False
        try:
            if not wifi.is_connected():
                wifi.connect()
        except Exception as e:
            print("[news] wifi connect failed:", e)
        try:
            return bool(wifi.is_connected())
        except Exception:
            return False

    print("[news] feeds:", len(feeds), "BLE:", bt is not None)

    touching = False
    touch_down = None
    start_scroll = 0
    last_seen = 0
    max_d2 = 0
    moved = False
    boot_down = None

    while True:
        now = time.ticks_ms()

        # ---- Finish a pending feed download ----
        if need_fetch:
            need_fetch = False
            feed = current_feed()
            if feed is None:
                status = "NO FEEDS"
                warn = True
                ble_status(status)
                dirty = True
            else:
                status = "LOADING..."
                warn = False
                dirty = True
                screen.clear(BG)
                draw_list(screen, feeds, feed_idx, current_articles(),
                          scroll, status, warn, feed["name"])
                if not ensure_wifi():
                    cache[feed["url"]] = ([], "NO WIFI")
                    status = "NO WIFI"
                    warn = True
                else:
                    headers = {"Accept":
                               "application/rss+xml, application/xml, "
                               "text/xml, */*"}
                    try:
                        xml = hw.http_get(feed["url"], timeout=timeout_s,
                                          headers=headers)
                    except Exception as e:
                        print("[news] http error:", e)
                        xml = None
                    if xml is None:
                        cache[feed["url"]] = ([], "FETCH FAILED")
                        status = "FETCH FAILED"
                        warn = True
                    else:
                        articles = parse_feed(xml, max_articles)
                        if not articles:
                            cache[feed["url"]] = ([], "NO ARTICLES")
                            status = "NO ARTICLES"
                            warn = True
                        else:
                            cache[feed["url"]] = (articles, None)
                            status = "%d ARTICLES" % len(articles)
                            warn = False
                print("[news] fetch:", feed["url"], status)
                ble_status(status)
                if view == "article" and not current_articles():
                    view = "list"
                dirty = True

        # ---- BLE Manager controls ----
        if bt is not None:
            try:
                while True:
                    ev = bt.poll_control()
                    if ev is None:
                        break
                    key, _value = ev
                    if key == "home":
                        print("[news] BLE home")
                        return
                    if key == "open":
                        name = bt.get_control_text("app")
                        try:
                            import ble_bus
                            ble_bus.request_open(name)
                        except Exception:
                            pass
                        return
                    if key in ("feed_name", "feed_url"):
                        continue
                    if key == "add_feed":
                        url = bt.get_control_text("feed_url").strip()
                        name = bt.get_control_text("feed_name").strip()
                        idx, err = _upsert_feed(feeds, name, url)
                        if err is not None:
                            msg = "ERR " + err
                            status = "BAD URL"
                            warn = True
                        else:
                            settings["feeds"] = feeds
                            try:
                                hw.save_settings(settings)
                            except Exception as e:
                                print("[news] save failed:", e)
                            feed_idx = idx
                            scroll = 0
                            cache.pop(feeds[idx]["url"], None)
                            need_fetch = True
                            msg = "ADDED " + feeds[idx]["name"][:16]
                            try:
                                bt.set_control("feed_url", b"")
                                bt.set_control("feed_name", b"")
                            except Exception:
                                pass
                            print("[news] BLE add feed:", feeds[idx]["url"])
                        ble_status(msg)
                        dirty = True
                        continue
                    if key == "del_feed":
                        if not feeds:
                            msg = "NO FEEDS"
                            status = "NO FEEDS"
                            warn = True
                        else:
                            name = feeds[feed_idx]["name"]
                            old_url = feeds[feed_idx]["url"]
                            _delete_feed(feeds, feed_idx)
                            cache.pop(old_url, None)
                            settings["feeds"] = feeds
                            try:
                                hw.save_settings(settings)
                            except Exception as e:
                                print("[news] save failed:", e)
                            scroll = 0
                            if not feeds:
                                feed_idx = 0
                                status = "NO FEEDS"
                                warn = True
                            else:
                                if feed_idx >= len(feeds):
                                    feed_idx = len(feeds) - 1
                                need_fetch = True
                                status = "LOADING..."
                                warn = False
                            msg = "DEL " + name[:16]
                            print("[news] BLE del feed:", old_url)
                        ble_status(msg)
                        dirty = True
                        continue
                    if key == "refresh":
                        refresh_current()
                        continue
                    if key == "next_feed":
                        if feeds:
                            select_feed(feed_idx + 1)
                        continue
                    if key == "prev_feed":
                        if feeds:
                            select_feed(feed_idx - 1)
                        continue
            except Exception as e:
                print("[news] BLE poll failed:", e)

        # ---- Touch ----
        p = touch.read()
        if p is not None:
            last_seen = now
            if not touching:
                touching = True
                touch_down = p
                start_scroll = article_scroll if view == "article" else scroll
                max_d2 = 0
                moved = False
            else:
                dx = p[0] - touch_down[0]
                dy = p[1] - touch_down[1]
                d2 = dx * dx + dy * dy
                if d2 > max_d2:
                    max_d2 = d2
                if not moved and abs(dy) > 16 and abs(dy) > abs(dx):
                    moved = True
                if moved:
                    delta = int(dy)
                    if view == "article":
                        lines_n = len(article_lines)
                        new_scroll = start_scroll - delta // ART_LINE_H
                        max_scroll = max(0, lines_n - ART_VISIBLE)
                        if new_scroll < 0:
                            new_scroll = 0
                        if new_scroll > max_scroll:
                            new_scroll = max_scroll
                        if new_scroll != article_scroll:
                            article_scroll = new_scroll
                            if not dirty:
                                update_article_body(screen, article_lines,
                                                    article_scroll)
                    else:
                        arts = current_articles()
                        new_scroll = start_scroll - delta // ROW_STEP
                        max_scroll = max(0, len(arts) - VISIBLE)
                        if new_scroll < 0:
                            new_scroll = 0
                        if new_scroll > max_scroll:
                            new_scroll = max_scroll
                        if new_scroll != scroll:
                            scroll = new_scroll
                            if not dirty:
                                redraw_list_area(screen, arts, scroll,
                                                 status, warn)
        elif touching and time.ticks_diff(now, last_seen) >= 90:
            if not moved and max_d2 <= 20 * 20:
                tx = touch_down[0]
                ty = touch_down[1]
                if view == "article":
                    if _in_rect(BTN_BACK, tx, ty):
                        view = "list"
                        dirty = True
                else:
                    if _in_rect(BTN_PREV, tx, ty):
                        select_feed(feed_idx - 1)
                    elif _in_rect(BTN_REFRESH, tx, ty):
                        refresh_current()
                    elif _in_rect(BTN_NEXT, tx, ty):
                        select_feed(feed_idx + 1)
                    elif ROW_TOP <= ty < ROW_TOP + VISIBLE * ROW_STEP:
                        row = (ty - ROW_TOP) // ROW_STEP
                        idx = scroll + row
                        arts = current_articles()
                        if 0 <= idx < len(arts):
                            article_idx = idx
                            article_lines = _article_lines(screen, arts[idx])
                            article_scroll = 0
                            view = "article"
                            dirty = True
            touching = False
            touch_down = None
            max_d2 = 0
            moved = False

        # ---- BOOT button ----
        if boot.pressed():
            if boot_down is None:
                boot_down = now
            elif time.ticks_diff(now, boot_down) >= 1200:
                print("[news] exiting")
                return
        else:
            if boot_down is not None:
                held = time.ticks_diff(now, boot_down)
                boot_down = None
                if held >= 40:
                    if view == "article":
                        view = "list"
                        dirty = True
                    else:
                        refresh_current()

        # ---- Draw ----
        if dirty:
            feed = current_feed()
            if view == "article":
                arts = current_articles()
                if 0 <= article_idx < len(arts):
                    draw_article(screen, arts[article_idx],
                                 feed["name"] if feed else "FEED",
                                 article_lines, article_scroll)
                else:
                    view = "list"
                    draw_list(screen, feeds, feed_idx, arts, scroll,
                              status, warn, feed["name"] if feed else "")
            else:
                draw_list(screen, feeds, feed_idx, current_articles(),
                          scroll, status, warn,
                          feed["name"] if feed else "")
            dirty = False

        time.sleep_ms(15)


if __name__ == "__main__":
    main()
