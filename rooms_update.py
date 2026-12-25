#!/usr/bin/env python3
"""rooms_update.py -- 14 Dec 2026 (Monkey, Pi). Keeps findyourmonkey.com/rooms.html fresh for Tony (rooms near Barnegat).
Daily: reads Craigslist rooms within 25 miles of 08005, remembers when each ad was first seen (rooms_seen.json), writes
rooms.json (the page renders it), commits + pushes ONLY those two files, and Telegrams Chris when new rooms show up.
rooms.json also has an "fb" list for Facebook/Marketplace finds (Muse, once it is wired in) -- this script keeps it.
Run by hand: python3 rooms_update.py [--no-push]"""
import html, json, re, subprocess, sys, time, urllib.request
from pathlib import Path

REPO = Path(__file__).parent
URL = "https://www.craigslist.org/search/city/barnegat-nj?cat=roo&postal=08005&radius=25"
OUT, SEEN = REPO / "rooms.json", REPO / "rooms_seen.json"
MAX_ROOM = 1300          # monthly; anything above is not "cheap" for one person


def fetch():
    req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64)"})
    h = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace")
    out = []
    for b in re.findall(r'<li class="cl-static-search-result".*?</li>', h, re.S):
        u = re.search(r'href="([^"]+)"', b)
        t = re.search(r'<div class="title">(.*?)</div>', b, re.S)
        p = re.search(r'<div class="price">\$([\d,]+)</div>', b)
        loc = re.search(r'<div class="location">\s*(.*?)\s*</div>', b, re.S)
        if not (u and t):
            continue
        title = html.unescape(t.group(1).strip())
        price = int(p.group(1).replace(",", "")) if p else None
        if price is not None and price < 50:      # $0 / $1 placeholders = "ask"
            price = None
        weekly = bool(re.search(r"week|wk\b", title, re.I)) or (price is not None and price < 400)
        monthly = price * 4.33 if (price and weekly) else price
        if monthly and monthly > MAX_ROOM:
            continue
        out.append({"t": title, "p": price, "per": "/week" if weekly else "/mo", "m": round(monthly) if monthly else None,
                    "where": html.unescape(loc.group(1).strip()) if loc else "", "h": u.group(1)})
    return out


def muse_finds(old):
    """Facebook finds dropped by Muse on the VPS job board (/opt/muse_link). Board unreachable -> keep what we had.
    Results older than 3 days are dropped so Tony never sees stale ads."""
    try:
        p = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", "fym-vps",
                            "cat /opt/muse_link/data/rooms-barnegat.json 2>/dev/null || echo '{}'"],
                           capture_output=True, text=True, timeout=45)
        if p.returncode:
            return old
        d = json.loads(p.stdout)
    except Exception as e:
        print("muse board not read:", e)
        return old
    if time.time() - d.get("at", 0) > 3 * 86400:
        return []
    out = []
    tf = REPO / "rooms_fb_titles.json"      # hand-made English titles by ad link
    titles = json.loads(tf.read_text()) if tf.exists() else {}
    for i in d.get("items", []):
        price, weekly = i.get("price"), i.get("period") == "week"
        monthly = price * 4.33 if (price and weekly) else price
        if monthly and monthly > MAX_ROOM:
            continue
        where = i.get("location", "")
        if monthly and (monthly < 500 or (monthly < 700 and re.search(r"studio|apartment|condo", i["title"], re.I))):
            where += " · Price looks too low. Could be per night or a scam. See it before paying."
        out.append({"t": titles.get(i["url"], i["title"]), "p": price, "per": "/week" if weekly else "/mo", "m": round(monthly) if monthly else None,
                    "where": where, "h": i["url"]})
    return out


def main():
    rooms = fetch()
    if not rooms:
        print("no rooms parsed -- Craigslist layout changed or blocked; page left as is")
        return 1
    seen = json.loads(SEEN.read_text()) if SEEN.exists() else {}
    today = time.strftime("%Y-%m-%d")
    new = []
    old = json.loads(OUT.read_text()) if OUT.exists() else {}
    fb = muse_finds(old.get("fb", []))
    for r in rooms + fb:
        if r["h"] not in seen:
            seen[r["h"]] = today
            new.append(r)
        r["first"] = seen[r["h"]]
    rooms.sort(key=lambda r: (r["m"] is None, r["m"] or 0))
    fb.sort(key=lambda r: (r["m"] is None, r["m"] or 0))
    data = {"checked": time.strftime("%a, %b %-d, %Y, %-I %p"), "cl": rooms,
            "split": old.get("split", []), "fb": fb}
    OUT.write_text(json.dumps(data, indent=1))
    SEEN.write_text(json.dumps(seen, indent=0))
    print(f"{len(rooms)} rooms, {len(fb)} from Facebook, {len(new)} new")
    if "--no-push" in sys.argv:
        return 0
    g = ["git", "-C", str(REPO)]
    subprocess.run(g + ["add", "rooms.json", "rooms_seen.json", "rooms_fb_titles.json"], check=True)
    if subprocess.run(g + ["diff", "--cached", "--quiet"]).returncode:
        subprocess.run(g + ["commit", "-m", f"rooms {today}: {len(rooms)} rooms, {len(new)} new"], check=True)
        subprocess.run(g + ["push", "origin", "main"], check=True)
    if new and len(new) < len(rooms) + len(fb):   # skip the very first run (everything is "new")
        lines = [f"{r['p'] and '$' + format(r['p'], ',') or '?'}{r['per']} {r['where']}: {r['t']}" for r in new[:6]]
        msg = f"🏠 {len(new)} new room(s) for Tony near Barnegat:\n" + "\n".join(lines) + "\nhttps://findyourmonkey.com/rooms.html"
        import shlex
        p = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", "monkey-rescue",
                        "sudo -n /root/MONKEY-RESCUE/bin/tg send " + shlex.quote(msg)], capture_output=True, timeout=60)
        print("telegram sent" if p.returncode == 0 else f"TELEGRAM FAILED: {p.stderr[-200:]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
