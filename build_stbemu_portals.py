import json, re, html, time, urllib.request
from datetime import datetime, timezone

BASE = "https://stbstalker.alaaeldinee.com/feeds/posts/default?alt=json&max-results=150&start-index={}"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
URL_RE = re.compile(r'https?://[^\s<>"\'|]+', re.I)
MAC_RE = re.compile(r'\b([0-9A-F]{2}(?:[:\-][0-9A-F]{2}){5})\b', re.I)
EXP_RE = re.compile(r'(?:expir\w*|exp\b\.?|until)\s*(?:on|date|at)?\s*[^\w\n]*\s*([^\n|]{3,40})', re.I)

def clean(c):
    t = re.sub(r'(?i)<br\s*/?>|</p>|</div>|</li>|</tr>', '\n', c)
    t = re.sub(r'<[^>]+>', ' ', t)
    return html.unescape(t).replace('\xa0', ' ')

def norm_portal(u):
    u = u.strip().rstrip('.,;)]')
    m = re.match(r'(https?)://([^/:]+)(:\d+)?(/.*)?$', u, re.I)
    if not m: return None
    scheme, host, port, path = m.group(1).lower(), m.group(2).lower(), m.group(3) or '', m.group(4) or '/'
    if (scheme == 'http' and port == ':80') or (scheme == 'https' and port == ':443'): port = ''
    path = re.sub(r'/+$', '', path)
    if path.endswith('/c') or path == '': path = (path or '') if path else ''
    path = path + '/' if path else '/c/'
    u = f"{scheme}://{host}{port}{path}"
    if re.search(r'(?i)get\.php|player_api|username=|\.m3u|type=m3u', u):
        return None
    if "blogger" in u or "googleusercontent" in u or "alaaeldinee" in u or "t.me" in u or "stbemuiptvcodes" in u or "wp-content" in u:
        return None
    return u

def parse_exp(s):
    s = s.strip()
    if not s or re.search(r'(?i)unlimit|never|9999', s): return None
    m = re.search(r'(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})', s)
    try:
        if m: return datetime(int(m.group(3)), int(m.group(2)), int(m.group(1)), tzinfo=timezone.utc)
        m = re.search(r'([A-Za-z]+)\s+(\d{1,2}),?\s+(\d{4})', s)
        if m: return datetime.strptime(f"{m.group(1)[:3]} {m.group(2)} {m.group(3)}", "%b %d %Y").replace(tzinfo=timezone.utc)
    except Exception: return None
    return None

portals = {}
posts = 0

def parse_text(text, date):
    current, last = None, None
    for line in text.split("\n"):
        m = URL_RE.search(line)
        if m:
            p = norm_portal(m.group(0))
            if p: current = p
        for mm in MAC_RE.findall(line):
            if not current: continue
            mac = mm.upper().replace('-', ':')
            macs = portals.setdefault(current, {})
            if mac not in macs:
                macs[mac] = {"mac": mac, "expiry": "", "date": date[:10]}
            last = macs[mac]
        e = EXP_RE.search(line)
        if e and last is not None:
            last["expiry"] = re.sub(r'\s+', ' ', e.group(1)).strip(" :➤-•")[:40]

def get_json(url):
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=40) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except Exception as e:
            print("retry", url, e); time.sleep(3)
    return None

# ---- Source 2: stbemuiptvcodes.com (WordPress) ----
WP = "https://stbemuiptvcodes.com/wp-json/wp/v2/{}?per_page=100&page={}&_fields=modified,content"
for kind in ("posts", "pages"):
    page = 1
    while True:
        data = get_json(WP.format(kind, page))
        if not data or not isinstance(data, list): break
        for p in data:
            body = p.get("content", {}).get("rendered", "")
            if not MAC_RE.search(body): continue
            posts += 1
            parse_text(clean(body), p.get("modified", ""))
        if len(data) < 100: break
        page += 1
        time.sleep(0.3)
print("stbemu posts:", posts)

now = datetime.now(timezone.utc)
removed = 0
for p in list(portals):
    for mac in list(portals[p]):
        d = parse_exp(portals[p][mac]["expiry"])
        if d is not None and d < now:
            del portals[p][mac]; removed += 1
    if not portals[p]: del portals[p]
print("expired removed:", removed)

out = {
    "source": "https://stbemuiptvcodes.com/",
    "last_updated": datetime.now(timezone.utc).isoformat(),
    "posts": posts,
    "portals_count": len(portals),
    "macs_count": sum(len(v) for v in portals.values()),
    "portals": [{"portal": p, "macs": [[x["mac"], x["expiry"], x["date"]] for x in m.values()]} for p, m in
                sorted(portals.items(), key=lambda kv: -len(kv[1]))],
}
with open("stbemu_portals.json", "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
print(posts, out["portals_count"], out["macs_count"])
