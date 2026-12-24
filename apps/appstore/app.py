"""App store for esp-OS.

Reads app sources from settings.json in this app folder:

  {
    "sources": [
      {"name": "My Apps", "repo": "owner/repo", "branch": "main", "path": "apps"},
      {"name": "More", "url": "https://raw.githubusercontent.com/owner/repo/main/appstore.json"}
    ]
  }

Each GitHub source uses raw.githubusercontent.com. The manifest file
(default appstore.json) is JSON with an "apps" list:

  {"apps_dir": "apps",
   "apps": [
    {"name": "Weather", "folder": "weather", "updated": "2026-12-22",
     "description": "Show current weather and forecast.",
     "files": ["app.py", "hardware.py", "settings.json"]}
  ]}

"apps_dir" is optional. It sets the folder in the repo that holds the app
folders. If omitted, app folders sit next to the manifest.
"updated" is optional and shows as the last update date in the detail page.
If hardware.py is not listed, the app store copies its own hardware.py.

Controls:
  The manifest can also list CSS themes from a css_dir folder:

    "css_dir": "OS/css",
    "css": [{"name": "Amber", "file": "amber.css",
             "description": "Amber terminal theme."}]

  List pages:
    Swipe left/right - next or previous page (4 items per page)
    Tap an app        - open app detail
    Tap UPDATE ALL    - update every installed app that has a new version
    Tap a CSS theme   - save it to /css, set it active and reboot
    BOOT short        - go to the next page (apps then CSS themes)
    Hold BOOT         - exit back to the app list
  Detail page:
    Tap INSTALL       - install the app (shown when not installed)
    Tap UPDATE        - update the app (active only when an update exists)
    Tap UNINSTALL     - remove the app (shown when installed)
    BOOT short        - back to the app list
    Hold BOOT         - exit back to the app list
"""

import json
import os
import time

_here = __file__.replace("\\", "/")
_app_dir = _here[: _here.rfind("/")] if "/" in _here else "."

import hardware as hw  # noqa: E402

# Use this app's settings.json, not the example app's file.
hw.SETTINGS_PATH = (_app_dir + "/settings.json") if _app_dir else "settings.json"

_PAL = hw.palette()
BG = _PAL["bg"]
TEXT = _PAL["text"]
MUTED = _PAL["muted"]
ACCENT = _PAL["accent"]
LINE = _PAL["border"]
WARN = _PAL["danger"]

ITEMS_PER_PAGE = 4
GRID_CX = (140, 326)
GRID_CY = (150, 304)
CIRCLE_R = 70

DETAIL_BTN_Y = 282
DETAIL_BTN_H = 46
BTN_INSTALL = (128, DETAIL_BTN_Y, 210, DETAIL_BTN_H)
BTN_UPDATE = (64, DETAIL_BTN_Y, 162, DETAIL_BTN_H)
BTN_UNINSTALL = (240, DETAIL_BTN_Y, 162, DETAIL_BTN_H)
BTN_UPDATE_ALL = (148, 406, 170, 32)

DEFAULT_SOURCES = [{
    "name": "Official Apps",
    "repo": "https://github.com/gxmanr911/micro-python-os-appstore",
    "branch": "main",
}]


def _apps_root():
    if "/" in _app_dir:
        parent = _app_dir[: _app_dir.rfind("/")]
        return parent if parent else "."
    return "."


def _clip(screen, text, max_width, scale=2):
    text = str(text)
    if screen.text_width(text, scale) <= max_width:
        return text
    if max_width <= screen.text_width("..", scale):
        return ".."
    cut = len(text)
    while cut > 1:
        cut -= 1
        test = text[:cut] + ".."
        if screen.text_width(test, scale) <= max_width:
            return test
    return ".."


def _wrap(screen, text, max_width, max_lines=4, scale=2):
    words = str(text).split()
    lines = []
    cur = ""
    cut = False
    for word in words:
        test = word if not cur else cur + " " + word
        if screen.text_width(test, scale) <= max_width:
            cur = test
        else:
            if cur:
                lines.append(cur)
            cur = word
        if len(lines) >= max_lines:
            cut = True
            break
    if cur and len(lines) < max_lines:
        lines.append(cur)
    out = []
    for line in lines:
        out.append(_clip(screen, line, max_width, scale))
    if cut and out:
        out[-1] = _clip(screen, out[-1] + "..", max_width, scale)
    return out


def _fmt_size(size):
    try:
        size = int(size)
    except Exception:
        size = 0
    if size >= 1024 * 1024:
        return "%.1f MB" % (size / 1048576.0)
    if size >= 1024:
        return "%.1f KB" % (size / 1024.0)
    return "%d B" % size


def _in_rect(rect, x, y):
    return (rect[0] <= x < rect[0] + rect[2] and
            rect[1] <= y < rect[1] + rect[3])


def _hit_app(x, y, page, app_count):
    limit = (CIRCLE_R + 4) * (CIRCLE_R + 4)
    for slot in range(ITEMS_PER_PAGE):
        idx = page * ITEMS_PER_PAGE + slot
        if idx >= app_count:
            break
        cx = GRID_CX[slot % 2]
        cy = GRID_CY[slot // 2]
        dx = x - cx
        dy = y - cy
        if dx * dx + dy * dy <= limit:
            return idx
    return None


def _url_path(text):
    return str(text).replace(" ", "%20")


def _fresh_url(url):
    """Add a cache-buster so GitHub raw always returns the newest file."""
    parts = []
    try:
        parts.append(str(time.ticks_ms()))
    except Exception:
        pass
    try:
        parts.append(str(int(time.time())))
    except Exception:
        pass
    stamp = "_".join(parts) if parts else "1"
    sep = "&" if "?" in url else "?"
    return url + sep + "cb=" + stamp


def _safe_rel(path, single=False):
    text = str(path or "").replace("\\", "/").strip()
    if not text:
        return None
    if text.startswith("/"):
        return None
    parts = []
    for part in text.split("/"):
        if part in ("", ".", ".."):
            return None
        for ch in part:
            if ch in "\\:*?\"<>|":
                return None
        parts.append(part)
    if not parts:
        return None
    if single and len(parts) != 1:
        return None
    return "/".join(parts)


def _github_owner_repo(source):
    repo = source.get("repo")
    if not repo:
        return None
    text = str(repo).strip()
    for prefix in ("https://", "http://"):
        if text.startswith(prefix):
            text = text[len(prefix):]
    if text.startswith("github.com/"):
        text = text[len("github.com/"):]
    text = text.split("?")[0].split("#")[0].strip("/")
    if text.endswith(".git"):
        text = text[:-4]
    parts = text.split("/")
    if len(parts) < 2 or not parts[0] or not parts[1]:
        return None
    return parts[0], parts[1]


def _github_branch_sha(owner, repo, branch):
    """Ask GitHub for the newest commit SHA on a branch."""
    url = "https://api.github.com/repos/%s/%s/commits/%s" % (
        owner, repo, _url_path(branch))
    headers = {
        "User-Agent": "esp-OS",
        "Accept": "application/vnd.github+json",
    }
    try:
        text = hw.http_get(_fresh_url(url), timeout=10, headers=headers)
    except Exception as e:
        print("[appstore] commit lookup failed:", e)
        return None
    if not text:
        return None
    try:
        data = json.loads(text)
    except Exception as e:
        print("[appstore] commit json failed:", e)
        return None
    if not isinstance(data, dict):
        return None
    sha = str(data.get("sha", "") or "")
    if len(sha) < 7:
        return None
    return sha


def source_base(source):
    if not isinstance(source, dict):
        return None
    base = source.get("base")
    if base:
        return str(base).rstrip("/") + "/"
    url = source.get("url")
    if url:
        text = str(url)
        pos = text.rfind("/")
        if pos < 0:
            return None
        return text[:pos + 1]
    parsed = _github_owner_repo(source)
    if parsed is None:
        return None
    owner, repo = parsed
    branch = str(source.get("branch", "main") or "main")
    path = str(source.get("path", "") or "").strip("/")
    base = "https://raw.githubusercontent.com/%s/%s/%s/" % (
        owner, repo, branch)
    if path:
        base += _url_path(path) + "/"
    return base


def manifest_url(source, base):
    if not isinstance(source, dict):
        return None
    url = source.get("url")
    if url:
        return str(url)
    if not base:
        return None
    manifest = str(source.get("manifest", "appstore.json") or "appstore.json")
    manifest = manifest.strip()
    if manifest.startswith("http://") or manifest.startswith("https://"):
        return manifest
    manifest = manifest.lstrip("/")
    if not manifest:
        manifest = "appstore.json"
    return base + _url_path(manifest)


def ensure_wifi():
    try:
        wifi = hw.WiFi()
        if not wifi.is_connected():
            wifi.connect()
        return wifi
    except Exception as e:
        print("[appstore] wifi error:", e)
        return None


def fetch_manifest(source, index):
    base = source_base(source)
    parsed = _github_owner_repo(source) if isinstance(source, dict) else None
    if parsed is not None and not source.get("base") and not source.get("url"):
        owner, repo = parsed
        branch = str(source.get("branch", "main") or "main")
        sha = _github_branch_sha(owner, repo, branch)
        if sha:
            base = "https://raw.githubusercontent.com/%s/%s/%s/" % (
                owner, repo, sha)
            path = str(source.get("path", "") or "").strip("/")
            if path:
                base += _url_path(path) + "/"
            print("[appstore] commit:", sha[:12])
        else:
            print("[appstore] commit lookup failed, using branch URL")
    murl = manifest_url(source, base)
    if not murl:
        return None, None, "BAD SOURCE %d" % (index + 1)
    print("[appstore] manifest:", murl)
    text = hw.http_get(_fresh_url(murl), timeout=15)
    if text is None:
        return None, None, "FETCH FAILED %d" % (index + 1)
    try:
        data = json.loads(text)
    except Exception as e:
        print("[appstore] bad json:", e)
        return None, None, "BAD JSON %d" % (index + 1)
    apps_dir = ""
    css_dir = ""
    raw_css = []
    if isinstance(data, dict):
        items = data.get("apps", [])
        raw_dir = data.get("apps_dir") or data.get("apps_path") or ""
        if raw_dir:
            apps_dir = _safe_rel(raw_dir, False) or ""
        raw_cdir = data.get("css_dir") or data.get("css_path") or ""
        if raw_cdir:
            css_dir = _safe_rel(raw_cdir, False) or ""
        raw_css = data.get("css") or []
    elif isinstance(data, list):
        items = data
    else:
        items = []
    if not isinstance(items, list):
        items = []
    if isinstance(raw_css, dict):
        raw_css = [raw_css]
    elif isinstance(raw_css, str):
        raw_css = [raw_css]
    elif not isinstance(raw_css, list):
        raw_css = []
    mpos = murl.rfind("/")
    manifest_base = murl[:mpos + 1] if mpos >= 0 else base
    apps_base = manifest_base
    if apps_dir:
        apps_base = apps_base + _url_path(apps_dir) + "/"
    css_base = manifest_base
    if css_dir:
        css_base = css_base + _url_path(css_dir) + "/"
    sname = str(source.get("name") or source.get("repo") or
                ("Source %d" % (index + 1)))
    apps = []
    for item in items:
        if isinstance(item, str):
            item = {"folder": item}
        if not isinstance(item, dict):
            continue
        folder = _safe_rel(item.get("folder") or item.get("name") or "", True)
        if not folder:
            continue
        name = str(item.get("name") or folder.replace("_", " "))
        description = str(item.get("description", ""))
        updated = str(item.get("updated", "") or "")
        files = item.get("files")
        if files is None:
            files = ["app.py"]
        elif isinstance(files, str):
            files = [files]
        elif not isinstance(files, list):
            files = []
        entries = []
        for entry in files:
            if isinstance(entry, str):
                rel = _safe_rel(entry, False)
                if not rel or not apps_base:
                    continue
                entries.append({
                    "path": rel,
                    "url": apps_base + _url_path(folder + "/" + rel),
                })
            elif isinstance(entry, dict):
                rel = _safe_rel(entry.get("path", ""), False)
                if not rel:
                    continue
                furl = entry.get("url")
                if not furl:
                    if not apps_base:
                        continue
                    furl = apps_base + _url_path(folder + "/" + rel)
                entries.append({"path": rel, "url": str(furl)})
        if not entries and apps_base:
            entries.append({
                "path": "app.py",
                "url": apps_base + _url_path(folder + "/app.py"),
            })
        apps.append({
            "name": name,
            "folder": folder,
            "description": description,
            "updated": updated,
            "files": entries,
            "source": sname,
        })
    css_list = []
    seen_css = {}
    for item in raw_css:
        if isinstance(item, str):
            file = _safe_rel(item, True)
            if not file or not file.lower().endswith(".css"):
                continue
            entry = {
                "name": file[:-4].replace("_", " "),
                "file": file,
                "description": "",
                "url": css_base + _url_path(file),
            }
        elif isinstance(item, dict):
            file = _safe_rel(item.get("file") or item.get("name") or "",
                             True)
            if not file:
                continue
            if not file.lower().endswith(".css"):
                file += ".css"
            url = item.get("url")
            if not url:
                url = css_base + _url_path(file)
            entry = {
                "name": str(item.get("name") or file[:-4].replace("_", " ")),
                "file": file,
                "description": str(item.get("description", "")),
                "url": str(url),
            }
        else:
            continue
        if entry["file"] in seen_css:
            continue
        seen_css[entry["file"]] = True
        css_list.append(entry)
    return apps, css_list, None


def fetch_all(sources):
    apps = []
    css = []
    errors = []
    seen = {}
    seen_css = {}
    for i, source in enumerate(sources):
        items, css_items, err = fetch_manifest(source, i)
        if err is not None:
            errors.append(err)
            print("[appstore]", err)
            continue
        for app in items:
            if app["folder"] in seen:
                continue
            seen[app["folder"]] = True
            apps.append(app)
        for item in css_items:
            if item["file"] in seen_css:
                continue
            seen_css[item["file"]] = True
            css.append(item)
    return apps, css, errors


def _mkdirs(path):
    text = str(path).replace("\\", "/")
    if not text:
        return
    if text.startswith("/"):
        cur = "/"
        parts = text.lstrip("/").split("/")
    else:
        cur = ""
        parts = text.split("/")
    for part in parts:
        if not part:
            continue
        if cur and not cur.endswith("/"):
            cur += "/"
        cur += part
        try:
            os.mkdir(cur)
        except OSError:
            pass


def _write_bytes(path, data):
    pos = path.rfind("/")
    if pos > 0:
        _mkdirs(path[:pos])
    with open(path, "wb") as f:
        f.write(data)


def _rmtree(path):
    try:
        names = os.listdir(path)
    except Exception:
        names = []
    for name in names:
        child = path + "/" + name
        try:
            os.remove(child)
        except Exception:
            _rmtree(child)
    try:
        os.rmdir(path)
    except Exception:
        pass


def is_installed(apps_root, folder):
    try:
        f = open(apps_root + "/" + folder + "/app.py", "rb")
        f.close()
        return True
    except Exception:
        return False


def check_app(app, apps_root, local_hw):
    """Download app files and return size and update status."""
    installed = is_installed(apps_root, app["folder"])
    total = 0
    has_update = False
    remote_hw = False
    files = app.get("files", [])
    for entry in files:
        rel = entry.get("path", "")
        if rel.lower() == "hardware.py":
            remote_hw = True
        url = entry.get("url")
        data = hw.http_get_bytes(_fresh_url(url), timeout=20)
        if data is None:
            return {
                "size": total,
                "has_update": False,
                "error": "FETCH FAILED " + rel,
            }
        total += len(data)
        if installed:
            local_path = apps_root + "/" + app["folder"] + "/" + rel
            try:
                with open(local_path, "rb") as f:
                    local = f.read()
            except Exception:
                local = None
            if local != data:
                print("[appstore] diff:", rel,
                      "local", len(local) if local is not None else -1,
                      "remote", len(data))
                has_update = True
    if not remote_hw:
        try:
            with open(local_hw, "rb") as f:
                total += len(f.read())
        except Exception:
            pass
    return {"size": total, "has_update": has_update, "error": None}


def install_app(app, apps_root, local_hw):
    folder_path = apps_root + "/" + app["folder"]
    _mkdirs(folder_path)
    has_hw = False
    files = app.get("files", [])
    for entry in files:
        rel = entry.get("path", "")
        if rel.lower() == "hardware.py":
            has_hw = True
        url = entry.get("url")
        print("[appstore] get:", url)
        data = hw.http_get_bytes(_fresh_url(url), timeout=20)
        if data is None:
            return False, "FAILED " + rel
        try:
            _write_bytes(folder_path + "/" + rel, data)
        except Exception as e:
            print("[appstore] write failed:", e)
            return False, "WRITE FAILED " + rel
    if not has_hw:
        try:
            with open(local_hw, "rb") as f:
                data = f.read()
            _write_bytes(folder_path + "/hardware.py", data)
        except Exception as e:
            print("[appstore] hardware copy failed:", e)
            return False, "HW COPY FAILED"
    return True, "INSTALLED " + app["name"]


def uninstall_app(app, apps_root):
    if app.get("folder") == "appstore":
        return False, "CANNOT UNINSTALL APP STORE"
    folder_path = apps_root + "/" + app["folder"]
    _rmtree(folder_path)
    if is_installed(apps_root, app["folder"]):
        return False, "UNINSTALL FAILED"
    return True, "UNINSTALLED " + app["name"]


def install_or_update(app, apps_root, local_hw, updating=False):
    ok, msg = install_app(app, apps_root, local_hw)
    if ok and updating:
        msg = "UPDATED " + app["name"]
    return ok, msg


def update_all(apps, installed, apps_root, local_hw):
    """Update every installed app that has a newer file. Returns counts."""
    updated = 0
    failed = 0
    for app in apps:
        if app["folder"] not in installed:
            continue
        detail = check_app(app, apps_root, local_hw)
        if detail.get("error"):
            failed += 1
            continue
        if not detail.get("has_update"):
            continue
        ok, _msg = install_or_update(app, apps_root, local_hw, True)
        if ok:
            updated += 1
        else:
            failed += 1
    return updated, failed


def draw_store(screen, apps, installed, page, message,
               warn=False, source_count=0):
    screen.clear(BG)
    total_pages = max(1, (len(apps) + ITEMS_PER_PAGE - 1) // ITEMS_PER_PAGE)
    if page > total_pages - 1:
        page = total_pages - 1
    if page < 0:
        page = 0
    screen.center_text("APP STORE", 22, ACCENT, 3)
    screen.center_text("%d APPS  PAGE %d/%d" % (
        len(apps), page + 1, total_pages), 52, MUTED, 2)

    if not apps:
        screen.center_text("NO APPS FOUND", 190, MUTED, 2)
    else:
        for slot in range(ITEMS_PER_PAGE):
            idx = page * ITEMS_PER_PAGE + slot
            if idx >= len(apps):
                break
            app = apps[idx]
            cx = GRID_CX[slot % 2]
            cy = GRID_CY[slot // 2]
            is_in = app["folder"] in installed
            border = ACCENT if is_in else LINE
            screen.circle(cx, cy, CIRCLE_R, border, False, 3)
            name_lines = _wrap(screen, app["name"], 112, 2, 2)
            desc_lines = _wrap(screen, app.get("description", ""),
                               92, 3, 1)
            total_h = len(name_lines) * 18 + len(desc_lines) * 11 + 4
            ty = cy - total_h // 2
            for line in name_lines:
                screen.center_text(line, ty, ACCENT if is_in else TEXT,
                                   2, cx=cx)
                ty += 18
            ty += 4
            for line in desc_lines:
                screen.center_text(line, ty, MUTED, 1, cx=cx)
                ty += 11

    if message:
        screen.center_text(_clip(screen, message, 300), 384,
                           WARN if warn else MUTED, 2)
    else:
        screen.center_text("SWIPE: PAGE  TAP: OPEN", 384, MUTED, 2)
    screen.rect(BTN_UPDATE_ALL[0], BTN_UPDATE_ALL[1],
                BTN_UPDATE_ALL[2], BTN_UPDATE_ALL[3], ACCENT, 2)
    screen.center_text("UPDATE ALL", BTN_UPDATE_ALL[1] + 9, ACCENT, 2, cx=233)
    screen.center_text("BOOT: NEXT  HOLD: EXIT", 442, MUTED, 1)
    screen.show()


def update_store_message(screen, message, warn):
    """Redraw only the store message line."""
    screen.fill_rect(57, 380, 352, 22, BG)
    if message:
        screen.center_text(_clip(screen, message, 300), 384,
                           WARN if warn else MUTED, 2)
    else:
        screen.center_text("SWIPE: PAGE  TAP: OPEN", 384, MUTED, 2)
    screen.show()


def draw_detail(screen, app, installed, detail, message, warn):
    screen.clear(BG)
    screen.center_text(_clip(screen, app["name"], 330), 28, ACCENT, 3)

    desc = app.get("description", "")
    lines = _wrap(screen, desc, 320, 4)
    y = 80
    if not lines:
        screen.center_text("NO DESCRIPTION", y, MUTED, 2)
    for line in lines:
        screen.text(line, 73, y, TEXT, None, 2)
        y += 24

    updated = app.get("updated") or "UNKNOWN"
    screen.center_text(_clip(screen, "LAST UPDATE: " + str(updated), 330),
                       188, MUTED, 2)
    size = detail.get("size", 0) if detail else 0
    screen.center_text("SIZE: " + _fmt_size(size), 212, MUTED, 2)

    if detail and detail.get("checking"):
        screen.center_text("CHECKING...", 238, MUTED, 2)
    elif message:
        screen.center_text(_clip(screen, message, 340), 238,
                           WARN if warn else MUTED, 2)

    if not installed:
        screen.rect(BTN_INSTALL[0], BTN_INSTALL[1],
                    BTN_INSTALL[2], BTN_INSTALL[3], ACCENT, 2)
        screen.center_text("INSTALL", DETAIL_BTN_Y + 15, TEXT, 2, cx=233)
    else:
        can_update = bool(detail and detail.get("has_update"))
        border = ACCENT
        color = ACCENT if can_update else TEXT
        screen.rect(BTN_UPDATE[0], BTN_UPDATE[1],
                    BTN_UPDATE[2], BTN_UPDATE[3], border, 2)
        screen.center_text("UPDATE" if can_update else "OPEN",
                           DETAIL_BTN_Y + 15, color, 2, cx=145)
        screen.rect(BTN_UNINSTALL[0], BTN_UNINSTALL[1],
                    BTN_UNINSTALL[2], BTN_UNINSTALL[3], LINE, 2)
        screen.center_text("UNINSTALL", DETAIL_BTN_Y + 15, TEXT, 2, cx=321)

    screen.center_text("BOOT: BACK", 372, MUTED, 2)
    screen.center_text("HOLD BOOT: EXIT", 396, MUTED, 2)
    screen.show()


def _boot_toggle_page(page, apps, css):
    """Next page after a short BOOT press, or None when there are no pages."""
    if not apps and not css:
        return None
    app_pages, css_pages = _page_counts(apps, css)
    total = app_pages + css_pages
    if total < 1:
        return None
    if page < 0:
        page = 0
    if page >= total:
        page = total - 1
    return (page + 1) % total


def _page_counts(apps, css):
    app_pages = ((len(apps) + ITEMS_PER_PAGE - 1) // ITEMS_PER_PAGE
                 if apps else 0)
    css_pages = ((len(css) + ITEMS_PER_PAGE - 1) // ITEMS_PER_PAGE
                 if css else 0)
    if app_pages + css_pages < 1:
        return 1, 0
    return app_pages, css_pages


def _board_root():
    root = _apps_root()
    if root.startswith("/"):
        text = root.rstrip("/")
        pos = text.rfind("/")
        return text[:pos] if pos > 0 else "/"
    pos = root.rfind("/")
    return root[:pos] if pos >= 0 else "."


def _join_path(root, name):
    if root == "/" or not root:
        return "/" + name
    return root.rstrip("/") + "/" + name


def _css_installed(css_dir, item):
    try:
        f = open(css_dir + "/" + item["file"], "rb")
        f.close()
        return True
    except Exception:
        return False


def _current_css(config_path):
    try:
        with open(config_path, "r") as f:
            cfg = json.load(f)
        theme = cfg.get("theme") if isinstance(cfg, dict) else None
        if isinstance(theme, dict):
            name = str(theme.get("css", "") or "")
            if name:
                if not name.lower().endswith(".css"):
                    name += ".css"
                return name
    except Exception:
        pass
    return "hacker.css"


def apply_css_theme(screen, item, css_dir, config_path):
    """Download one CSS file, save it to /css and set it active."""
    data = hw.http_get_bytes(_fresh_url(item["url"]), timeout=20)
    if data is None:
        return False, "CSS FETCH FAILED"
    try:
        _mkdirs(css_dir)
        _write_bytes(css_dir + "/" + item["file"], data)
    except Exception as e:
        print("[appstore] css write failed:", e)
        return False, "CSS WRITE FAILED"
    cfg = {}
    try:
        with open(config_path, "r") as f:
            loaded = json.load(f)
        if isinstance(loaded, dict):
            cfg = loaded
    except Exception:
        cfg = {}
    theme = cfg.get("theme")
    if not isinstance(theme, dict):
        theme = {}
        cfg["theme"] = theme
    theme["css"] = item["file"]
    try:
        tmp = config_path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(cfg, f)
        try:
            os.rename(tmp, config_path)
        except Exception:
            with open(config_path, "w") as f:
                json.dump(cfg, f)
            try:
                os.remove(tmp)
            except Exception:
                pass
    except Exception as e:
        print("[appstore] css config save failed:", e)
        return False, "CONFIG SAVE FAILED"
    return True, "CSS SET: " + item["name"]


def _reboot():
    """Restart the OS so the new CSS theme applies everywhere."""
    try:
        import machine
        if hasattr(machine, "soft_reset"):
            print("[appstore] soft reboot")
            machine.soft_reset()
    except Exception as e:
        print("[appstore] soft reboot failed:", e)
    try:
        hw.Power().reset()
    except Exception as e:
        print("[appstore] reboot failed:", e)


def draw_css_store(screen, css, current, css_dir, page, message="",
                   warn=False, source_count=0):
    screen.clear(BG)
    total_pages = max(1, (len(css) + ITEMS_PER_PAGE - 1) // ITEMS_PER_PAGE)
    if page > total_pages - 1:
        page = total_pages - 1
    if page < 0:
        page = 0
    screen.center_text("CSS THEMES", 22, ACCENT, 3)
    screen.center_text("%d THEMES  PAGE %d/%d" % (
        len(css), page + 1, total_pages), 52, MUTED, 2)
    if not css:
        screen.center_text("NO CSS THEMES FOUND", 190, MUTED, 2)
    else:
        for slot in range(ITEMS_PER_PAGE):
            idx = page * ITEMS_PER_PAGE + slot
            if idx >= len(css):
                break
            item = css[idx]
            cx = GRID_CX[slot % 2]
            cy = GRID_CY[slot // 2]
            active = (item["file"] == current)
            installed = _css_installed(css_dir, item)
            border = ACCENT if active else LINE
            state = "ACTIVE" if active else (
                "INSTALLED" if installed else "TAP: APPLY")
            screen.circle(cx, cy, CIRCLE_R, border, False, 3)
            name_lines = _wrap(screen, item["name"], 112, 2, 2)
            desc_lines = _wrap(screen, item.get("description", ""),
                               92, 2, 1)
            total_h = (len(name_lines) * 18 + len(desc_lines) * 11 + 16)
            ty = cy - total_h // 2
            for line in name_lines:
                screen.center_text(line, ty,
                                   ACCENT if active else TEXT,
                                   2, cx=cx)
                ty += 18
            for line in desc_lines:
                screen.center_text(line, ty, MUTED, 1, cx=cx)
                ty += 11
            screen.center_text(state, ty + 2,
                               ACCENT if active else MUTED, 1, cx=cx)
    if message:
        screen.center_text(_clip(screen, message, 300), 384,
                           WARN if warn else MUTED, 2)
    else:
        screen.center_text("SWIPE: PAGE  TAP: APPLY", 384, MUTED, 2)
    screen.center_text("BOOT: NEXT  HOLD: EXIT", 442, MUTED, 1)
    screen.show()


def load_all(screen, sources, apps_root):
    if not sources:
        message = "ADD SOURCES IN settings.json"
        draw_store(screen, [], set(), 0, message, True, 0)
        return [], [], set(), message, True
    draw_store(screen, [], set(), 0, "LOADING SOURCES...", False,
               len(sources))
    ensure_wifi()
    apps, css, errors = fetch_all(sources)
    installed = set()
    for app in apps:
        if is_installed(apps_root, app["folder"]):
            installed.add(app["folder"])
    if errors:
        message = errors[0]
        if len(errors) > 1:
            message = "%s (+%d)" % (message, len(errors) - 1)
        warn = True
    elif not apps and not css:
        message = "NO APPS IN SOURCES"
        warn = True
    elif apps:
        message = "TAP AN APP TO OPEN"
        warn = False
    else:
        message = "TAP A CSS THEME TO APPLY"
        warn = False
    return apps, css, installed, message, warn


def _load_sources():
    cfg = hw.load_settings({"sources": []})
    sources = cfg.get("sources", []) if isinstance(cfg, dict) else []
    if isinstance(sources, dict):
        sources = [sources]
    if not isinstance(sources, list):
        sources = []
    if not sources:
        sources = list(DEFAULT_SOURCES)
    return sources


def main():
    screen = hw.Screen(auto_refresh=False)
    touch = hw.TouchPad()
    boot = hw.Button()

    apps_root = _apps_root()
    board_root = _board_root()
    css_dir = _join_path(board_root, "css")
    config_path = _join_path(board_root, "config.json")
    local_hw = _app_dir + "/hardware.py"
    sources = _load_sources()

    apps = []
    css = []
    installed = set()
    page = 0
    view = "list"
    selected = None
    detail = None
    message = ""
    warn = False
    apps, css, installed, message, warn = load_all(
        screen, sources, apps_root)

    dirty = True
    touching = False
    touch_down = None
    last_pos = None
    last_seen = 0
    start_page = 0
    max_d2 = 0
    boot_down = None

    while True:
        now = time.ticks_ms()

        p = touch.read()
        if p is not None:
            last_seen = now
            if not touching:
                touching = True
                touch_down = p
                last_pos = p
                start_page = page
                max_d2 = 0
            else:
                last_pos = p
                dx = p[0] - touch_down[0]
                dy = p[1] - touch_down[1]
                d2 = dx * dx + dy * dy
                if d2 > max_d2:
                    max_d2 = d2
        elif touching and time.ticks_diff(now, last_seen) >= 90:
            dx = last_pos[0] - touch_down[0]
            dy = last_pos[1] - touch_down[1]
            if abs(dx) >= 35 and abs(dx) > abs(dy):
                if view == "list":
                    app_pages, css_pages = _page_counts(apps, css)
                    total_pages = app_pages + css_pages
                    new_page = start_page
                    if dx < 0:
                        new_page += 1
                    else:
                        new_page -= 1
                    if new_page < 0:
                        new_page = 0
                    if new_page > total_pages - 1:
                        new_page = total_pages - 1
                    if new_page != page:
                        page = new_page
                        dirty = True
                elif dx > 0:
                    view = "list"
                    selected = None
                    detail = None
                    message = ""
                    warn = False
                    dirty = True
            elif max_d2 <= 20 * 20:
                x = touch_down[0]
                y = touch_down[1]
                if view == "list":
                    app_pages, css_pages = _page_counts(apps, css)
                    if page < app_pages:
                        idx = None
                        if _in_rect(BTN_UPDATE_ALL, x, y):
                            message = "UPDATING ALL..."
                            warn = False
                            update_store_message(screen, message, False)
                            ensure_wifi()
                            updated, failed = update_all(
                                apps, installed, apps_root, local_hw)
                            if failed:
                                message = "UPDATED %d  FAILED %d" % (
                                    updated, failed)
                                warn = True
                            elif updated:
                                message = "UPDATED %d APPS" % updated
                                warn = False
                            else:
                                message = "ALL UP TO DATE"
                                warn = False
                            update_store_message(screen, message, warn)
                        else:
                            idx = _hit_app(x, y, page, len(apps))
                        if idx is not None:
                            selected = apps[idx]
                            view = "detail"
                            detail = {"size": 0, "has_update": False,
                                      "checking": True}
                            message = "CHECKING..."
                            warn = False
                            draw_detail(screen, selected,
                                        selected["folder"] in installed,
                                        detail, message, warn)
                            ensure_wifi()
                            detail = check_app(selected, apps_root, local_hw)
                            detail["checking"] = False
                            if detail.get("error"):
                                message = detail["error"]
                                warn = True
                            elif selected["folder"] in installed:
                                if detail.get("has_update"):
                                    message = "UPDATE AVAILABLE"
                                    warn = False
                                else:
                                    message = "UP TO DATE"
                                    warn = False
                            else:
                                message = "NOT INSTALLED"
                                warn = False
                            dirty = True
                    else:
                        idx = _hit_app(x, y, page - app_pages, len(css))
                        if idx is not None:
                            item = css[idx]
                            update_store_message(screen, "APPLYING CSS...",
                                                 False)
                            ensure_wifi()
                            ok, msg = apply_css_theme(
                                screen, item, css_dir, config_path)
                            if ok:
                                screen.clear(BG)
                                screen.center_text("CSS THEME", 170,
                                                   ACCENT, 3)
                                screen.center_text(
                                    _clip(screen, item["name"], 330),
                                    222, TEXT, 2)
                                screen.center_text("REBOOTING...", 270,
                                                   MUTED, 2)
                                screen.show()
                                time.sleep_ms(1200)
                                _reboot()
                                return
                            message = msg
                            warn = True
                            update_store_message(screen, message, warn)
                else:
                    is_in = selected["folder"] in installed
                    if not is_in:
                        if _in_rect(BTN_INSTALL, x, y):
                            draw_detail(screen, selected, False, detail,
                                        "INSTALLING...", False)
                            ok, msg = install_or_update(
                                selected, apps_root, local_hw, False)
                            if ok:
                                installed.add(selected["folder"])
                                if detail is not None:
                                    detail["has_update"] = False
                            message = msg
                            warn = not ok
                            dirty = True
                            time.sleep_ms(150)
                    else:
                        if _in_rect(BTN_UNINSTALL, x, y):
                            draw_detail(screen, selected, True, detail,
                                        "UNINSTALLING...", False)
                            ok, msg = uninstall_app(selected, apps_root)
                            if ok:
                                installed.discard(selected["folder"])
                                if detail is not None:
                                    detail["has_update"] = False
                            message = msg
                            warn = not ok
                            dirty = True
                            time.sleep_ms(150)
                        elif _in_rect(BTN_UPDATE, x, y):
                            if detail and detail.get("has_update"):
                                draw_detail(screen, selected, True, detail,
                                            "UPDATING...", False)
                                ok, msg = install_or_update(
                                    selected, apps_root, local_hw, True)
                                if ok:
                                    if detail is not None:
                                        detail["has_update"] = False
                                message = msg
                                warn = not ok
                                dirty = True
                                time.sleep_ms(150)
                            else:
                                # No update: OPEN button starts the app via
                                # the launcher.
                                try:
                                    import ble_bus
                                    ble_bus.request_open(
                                        selected["folder"])
                                except Exception as e:
                                    print("[appstore] open request failed:", e)
                                print("[appstore] opening:",
                                      selected["folder"])
                                return
            touching = False
            touch_down = None
            last_pos = None
            max_d2 = 0

        if boot.pressed():
            if boot_down is None:
                boot_down = now
            elif time.ticks_diff(now, boot_down) >= 1200:
                print("[appstore] exiting to app list")
                return
        else:
            if boot_down is not None:
                held = time.ticks_diff(now, boot_down)
                boot_down = None
                if held >= 40:
                    if view == "detail":
                        view = "list"
                        selected = None
                        detail = None
                        message = ""
                        warn = False
                        dirty = True
                    else:
                        new_page = _boot_toggle_page(page, apps, css)
                        if new_page is not None:
                            page = new_page
                            message = ""
                            warn = False
                            dirty = True
                        else:
                            apps, css, installed, message, warn = load_all(
                                screen, sources, apps_root)
                            page = 0
                            dirty = True

        if dirty:
            app_pages, css_pages = _page_counts(apps, css)
            if view == "detail" and selected is not None:
                draw_detail(screen, selected,
                            selected["folder"] in installed,
                            detail, message, warn)
            elif page < app_pages:
                draw_store(screen, apps, installed, page, message,
                           warn, len(sources))
            else:
                draw_css_store(screen, css, _current_css(config_path),
                               css_dir, page - app_pages, message, warn,
                               len(sources))
            dirty = False

        time.sleep_ms(15)


if __name__ == "__main__":
    main()
