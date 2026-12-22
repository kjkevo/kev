#!/usr/bin/env python3
"""Data tools for the reels-agent skill. Standard library only. See SKILL.md."""
import argparse, csv, html, json, os, re, statistics, sys, time
import urllib.error, urllib.parse, urllib.request
from collections import defaultdict

API = "https://api.apify.com/v2"
ACTORS = {
    "reels": "apify~instagram-reel-scraper",
    "profile": "apify~instagram-profile-scraper",
    "search": "apify~instagram-search-scraper",
}
PARTS = ("niche", "offer", "audience", "voice", "story")


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save(data, path):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
    print(f"wrote {path}")


def call(path, body=None):
    headers = {"Content-Type": "application/json"}
    if os.environ.get("APIFY_TOKEN"):  # otherwise a network proxy may add the key
        headers["Authorization"] = "Bearer " + os.environ["APIFY_TOKEN"]
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        sys.exit(f"Apify answered {e.code}: {e.read().decode(errors='replace')[:500]}")
    except urllib.error.URLError as e:
        sys.exit(f"Could not reach api.apify.com: {e.reason}. Is the host allowed and a key set?")


def clean_handle(h):
    h = re.sub(r"^https?://(www\.)?instagram\.com/", "", h.strip())
    return h.lstrip("@").split("/")[0].split("?")[0].lower()


def actor_input(kind, targets, limit, transcript):
    if kind == "search":
        # one run per keyword is not needed: the actor takes a comma separated list
        return {"search": ",".join(targets), "searchType": "user", "searchLimit": limit}
    handles = [clean_handle(t) for t in targets]
    if kind == "profile":
        return {"usernames": handles}
    body = {"username": handles, "resultsLimit": limit}
    if transcript:
        body["includeTranscript"] = True
    return body


def normalize(r):
    """Map an Apify item, or a hand-made row, to one shape. None if it isn't a usable video."""
    def pick(*keys):
        return next((r[k] for k in keys if r.get(k) not in (None, "")), None)

    def num(*keys):
        v = pick(*keys)
        try:
            return int(float(str(v).replace(",", "")))
        except ValueError:
            return None

    url, user = pick("url"), pick("ownerUsername", "username")
    plays = num("videoPlayCount", "plays", "videoViewCount")
    if not url or not user or plays is None or plays < 0:
        return None
    code = re.search(r"/(?:reels?|p|tv)/([\w-]+)", url)
    return {
        "id": pick("shortCode") or (code.group(1) if code else url),
        "url": url, "username": clean_handle(user), "plays": plays,
        "likes": num("likesCount", "likes"), "comments": num("commentsCount", "comments"),
        "shares": num("sharesCount", "shares"), "date": pick("timestamp", "date"),
        "seconds": pick("videoDuration", "seconds"),
        "pinned": str(pick("isPinned", "pinned") or "").lower() in ("true", "1", "yes"),
        "caption": pick("caption") or "", "transcript": pick("transcript") or "",
    }


def normalize_all(rows):
    out = {}
    for r in rows:
        v = normalize(r)
        if v:
            out[v["id"]] = v
    print(f"{len(out)} usable videos out of {len(rows)} rows, "
          f"{sum(bool(v['transcript']) for v in out.values())} with a transcript")
    if not out:
        sys.exit("No usable videos: is the account private, misspelled, or without reels?")
    return list(out.values())


def cmd_fetch(a):
    body = actor_input(a.kind, a.targets, a.limit, a.transcript)
    q = urllib.parse.urlencode({"maxTotalChargeUsd": a.max_usd})
    run = call(f"/acts/{ACTORS[a.kind]}/runs?{q}", body)["data"]
    print(f"run {run['id']} started, capped at ${a.max_usd}", flush=True)
    while run["status"] in ("READY", "RUNNING", "TIMING-OUT", "ABORTING"):
        time.sleep(5)
        run = call(f"/actor-runs/{run['id']}")["data"]
    print(f"{run['status']}, cost ${run.get('usageTotalUsd') or 0:.3f}")
    if run["status"] != "SUCCEEDED":
        print("WARNING: the run did not finish, so results may be partial", file=sys.stderr)
    rows = call(f"/datasets/{run['defaultDatasetId']}/items?clean=true")
    if a.kind == "reels":
        rows = normalize_all(rows)
        missing = {clean_handle(t) for t in a.targets} - {r["username"] for r in rows}
        if missing:
            print("WARNING: nothing returned for", ", ".join(sorted(missing)), file=sys.stderr)
    save(rows, a.out)


def cmd_schema(a):
    build = call(f"/acts/{ACTORS[a.kind]}/builds/default")["data"]
    schema = build.get("inputSchema") or build.get("actorDefinition", {}).get("input")
    schema = json.loads(schema) if isinstance(schema, str) else schema
    props = schema["properties"]
    for k, p in props.items():
        print(f"{k} ({p.get('type')}): {p.get('title', '')} {p.get('enum', '')}")
    unknown = set(actor_input(a.kind, ["x"], 1, True)) - set(props)
    print("NOT ACCEPTED ANY MORE: " + ", ".join(sorted(unknown)) if unknown else "all our inputs are accepted")


def cmd_import(a):
    if a.file.lower().endswith(".json"):
        rows = load(a.file)
    else:
        with open(a.file, encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
    save(normalize_all(rows), a.out)


def rank(videos, mult, floor, min_videos=1):
    by = defaultdict(list)
    for v in videos:
        by[v["username"]].append(v)
    # Collab posts come back under the partner's name. With a handful of videos there is no "normal".
    by = {u: vs for u, vs in by.items() if len(vs) >= min_videos}
    videos = [v for vs in by.values() for v in vs]
    for vs in by.values():
        # Pinned posts are hand-picked hits, so they would inflate what is "normal".
        base = [v["plays"] for v in vs if not v["pinned"]] or [v["plays"] for v in vs]
        med = max(statistics.median(base), 1)
        for v in vs:
            v["median"] = med
            v["outlier"] = round(v["plays"] / med, 1)
            v["viral"] = v["plays"] >= mult * med and v["plays"] >= floor
    return sorted(videos, key=lambda v: (-v["viral"], -v["plays"]))


def cmd_rank(a):
    vs = rank(load(a.file), a.mult, a.floor, a.min_videos)
    print(f"{sum(v['viral'] for v in vs)} viral of {len(vs)} (>= {a.mult}x median and >= {a.floor:,} plays)")
    for v in vs[:25]:
        print(f"{v['plays']:>12,} {v['outlier']:>6}x @{v['username']} {v['url']} {v['caption'][:60]!r}")
    save(vs, a.out)


def tally(videos, labels, prior=10):
    """Hit rate per label over ALL non-pinned videos, shrunk toward the overall rate."""
    vs = [v for v in videos if not v["pinned"]]
    missing = [v["id"] for v in vs if not all(labels.get(v["id"], {}).get(k) for k in ("subtopic", "format"))]
    if missing:
        sys.exit(f"{len(missing)} videos have no subtopic/format label, e.g. {missing[:5]}")
    if not vs:
        sys.exit("No unpinned videos to count")
    overall = sum(v["viral"] for v in vs) / len(vs)
    out = {"overall_rate": overall, "videos": len(vs)}
    for kind in ("subtopic", "format"):
        g = defaultdict(list)
        for v in vs:
            g[labels[v["id"]][kind]].append(v)
        out[kind + "s"] = sorted(({
            "name": n, "videos": len(x), "viral": sum(v["viral"] for v in x),
            "creators": len({v["username"] for v in x if v["viral"]}),
            "rate": sum(v["viral"] for v in x) / len(x),
            "score": (sum(v["viral"] for v in x) + prior * overall) / (len(x) + prior),
        } for n, x in g.items()), key=lambda t: (-t["score"], -t["viral"], t["name"]))
    return out


def cmd_tally(a):
    t = tally(load(a.ranked), load(a.labels))
    print(f"overall: {t['overall_rate']:.0%} of {t['videos']} videos went viral")
    for kind, n in (("subtopics", 5), ("formats", 6)):
        print(f"\n{kind} (top {n} marked *)")
        for i, r in enumerate(t[kind]):
            weak = "  <- only one creator" if r["viral"] and r["creators"] < 2 else ""
            print(f"{'*' if i < n else ' '} {r['name']}: {r['viral']}/{r['videos']} viral ({r['rate']:.0%}){weak}")
        if len(t[kind]) < n:
            print(f"WARNING: fewer than {n} {kind}; labels are too broad", file=sys.stderr)
    save(t, a.out)


def brands(an):
    """One account, or several brands that share the 30 ideas."""
    return an.get("brands") or [{"name": "Your brand", "handle": an["handle"], "profile": an["profile"]}]


def problems(an, ranked):
    p = []
    subs, fmts = an["subtopics"], an["formats"]
    if len(set(subs)) != 5: p.append("need exactly 5 subtopics")
    if len(set(fmts)) != 6: p.append("need exactly 6 formats")
    cells = [(i["subtopic"], i["format"]) for i in an["ideas"]]
    want = {(s, f) for s in subs for f in fmts}
    p += [f"no idea for {c}" for c in sorted(want - set(cells))]
    p += [f"unknown cell {c}" for c in sorted(set(cells) - want)]
    p += [f"more than one idea for {c}" for c in sorted(set(cells)) if cells.count(c) > 1]
    words = lambda s: re.findall(r"[\w']+", s.lower().replace("’", "'"))
    hooks, openings, urls = {}, {}, {v["url"] for v in ranked}
    captions = [(" ".join(words(v["caption"] + " " + v["transcript"])), v["url"]) for v in ranked]
    for n, i in enumerate(an["ideas"], 1):
        for k in ("hook", "on_screen", "idea", "beats", "cta", "why"):
            if not i.get(k): p.append(f"idea {n} has no {k}")
        w = words(i.get("hook", ""))
        full, start = " ".join(w), " ".join(w[:3])
        if len(w) > 20: p.append(f"idea {n}: hook has {len(w)} words, the limit is 20")
        if full in hooks: p.append(f"ideas {hooks[full]} and {n} have the same hook")
        elif start in openings: p.append(f"ideas {openings[start]} and {n} both open with '{start}'")
        hooks.setdefault(full, n); openings.setdefault(start, n)
        if len(w) >= 5:
            p += [f"idea {n}: hook is copied from {u}" for c, u in captions if f" {full} " in f" {c} "][:1]
        if i.get("inspired_by") not in urls:
            p.append(f"idea {n}: inspired_by is not a fetched video")
    for b in brands(an):
        p += [f"{b['name']} profile has no {k}" for k in PARTS if not b["profile"].get(k, {}).get("summary")]
    if an.get("brands"):
        names = {b["name"] for b in an["brands"]}
        p += [f"idea {n} has an unknown brand" for n, i in enumerate(an["ideas"], 1) if i.get("brand") not in names]
    return p


CSS = """:root{color-scheme:light dark;--bg:light-dark(#dff1f7,#06222e);--fg:light-dark(#06222e,#e6f5fa);--mut:light-dark(#3d5a66,#9dbccb);--line:light-dark(#a9cad6,#24485a);--acc:light-dark(#b8004f,#ff7fb0);--card:light-dark(#fff,#0c3141)}
:root[data-theme=light]{color-scheme:light}:root[data-theme=dark]{color-scheme:dark}
*{box-sizing:border-box;min-width:0}body{margin:0 auto;max-width:1000px;padding:40px 16px;background:var(--bg);color:var(--fg);font:16px/1.55 Inter,system-ui,sans-serif}
h1,h2,h3,summary b{font-family:'Space Grotesk',Inter,system-ui,sans-serif;font-weight:500;line-height:1.15}
h1{font-size:clamp(32px,6vw,52px);margin:0 0 12px}h2{font-size:28px;margin:56px 0 12px}h3{font-size:20px;margin:28px 0 8px}
a{color:var(--acc);overflow-wrap:anywhere}.m{color:var(--mut);font-size:14px}.s{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:14px}
td,th{text-align:left;vertical-align:top;padding:8px;border-bottom:1px solid var(--line)}.n{text-align:right;font-variant-numeric:tabular-nums}
details{background:var(--card);border-radius:8px;margin:8px 0;padding:14px 16px}summary{cursor:pointer}
summary b{font-size:19px}dt{font-weight:600;margin-top:10px}dd{margin:0}ol{margin:0;padding-left:20px}
nav{display:flex;flex-wrap:wrap;gap:8px}button{min-height:44px;padding:0 16px;border:1px solid var(--fg);border-radius:22px;background:none;color:inherit;font:inherit;cursor:pointer}
button[aria-pressed=true]{background:var(--fg);color:var(--bg)}:focus-visible{outline:3px solid var(--acc);outline-offset:2px}"""
FILTER = """<script>{const bs=[...document.querySelectorAll('nav button')];bs.forEach(b=>b.onclick=()=>{bs.forEach(x=>x.setAttribute('aria-pressed',x===b));
document.querySelectorAll('details').forEach(d=>d.hidden=b.value!==''&&d.dataset.b!==b.value)})}</script>"""


def render(an, ranked, t):
    def e(s): return html.escape(str(s if s is not None else ""))
    def link(u, text): return f'<a href="{e(u)}">{e(text)}</a>' if str(u).startswith("https://") else e(text)
    def table(head, rows):
        ths = "".join(f"<th{' class=n' if h[0] == '#' else ''}>{e(h.lstrip('#'))}</th>" for h in head)
        trs = "".join("<tr>" + "".join(f"<td{' class=n' if h[0] == '#' else ''}>{c}</td>" for h, c in zip(head, r)) + "</tr>" for r in rows)
        return f"<div class=s><table><tr>{ths}</tr>{trs}</table></div>"
    who = an["handle"] if an.get("brands") else "@" + an["handle"]
    o = [f"<!DOCTYPE html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
         f"<title>30 reel ideas for {e(who)}</title>"
         "<meta name='claude:search' content='A plan of 30 short video ideas with hooks, shots and calls to action, plus the viral videos, subtopics and formats behind them.'>"
         "<link rel=stylesheet href='https://fonts.googleapis.com/css2?family=Inter:wght@400;600&family=Space+Grotesk:wght@500&display=swap'>"
         f"<style>{CSS}</style>",
         f"<h1>30 reel ideas for {e(who)}</h1><p class=m>Based on {t['videos']} videos from "
         f"{len({v['username'] for v in ranked})} creators. {t['overall_rate']:.0%} of them went viral.</p>"]
    o.append("<h2>30 video ideas</h2>")
    if an.get("brands"):
        o.append("<nav aria-label='Show ideas for'><button value='' aria-pressed=true>All</button>" + "".join(
            f"<button value=\"{e(b['name'])}\" aria-pressed=false>{e(b['name'])}</button>" for b in an["brands"]) + "</nav>")
    n = 0
    for s in an["subtopics"]:
        o.append(f"<h3>{e(s)}</h3>")
        for f in an["formats"]:
            n += 1
            i = next(x for x in an["ideas"] if (x["subtopic"], x["format"]) == (s, f))
            o.append(f"<details data-b=\"{e(i.get('brand', ''))}\"><summary><span class=m>{n}. {e(' · '.join(filter(None, [i.get('brand'), f])))}</span><br><b>{e(i['hook'])}</b></summary><dl>"
                     f"<dt>On screen</dt><dd>{e(i['on_screen'])}</dd><dt>Idea</dt><dd>{e(i['idea'])}</dd>"
                     f"<dt>Shots</dt><dd><ol>{''.join(f'<li>{e(b)}</li>' for b in i['beats'])}</ol></dd>"
                     f"<dt>Call to action</dt><dd>{e(i['cta'])}</dd><dt>Why it should work</dt><dd>{e(i['why'])} "
                     f"{link(i['inspired_by'], 'See the original')}</dd></dl></details>")
    o.append("<h2>What goes viral most often</h2>")
    for kind in ("subtopics", "formats"):
        o.append(f"<h3>{kind.title()}</h3>" + table([kind[:-1].title(), "#Viral", "#Videos", "#Hit rate", "#Creators with a hit"],
                 [[("<b>%s</b>" if r["name"] in an[kind] else "%s") % e(r["name"]), r["viral"], r["videos"], f"{r['rate']:.0%}", r["creators"]] for r in t[kind]]))
    o.append("<p class=m>Bold rows were used for the ideas. The order allows for small samples.</p><h2>Top creators</h2>"
             + table(["Creator", "#Followers", "Why they are here"], [[link("https://www.instagram.com/" + c["username"] + "/", "@" + c["username"]),
                      f"{c['followers']:,}" if c.get("followers") else "unknown", e(c.get("why"))] for c in an["creators"]])
             + "<h2>Their viral videos</h2>" + table(["Video", "Creator", "#Plays", "#Times their median"],
                [[link(v["url"], (v["caption"] or v["transcript"] or "Untitled")[:90]), "@" + e(v["username"]), f"{v['plays']:,}", f"{v['outlier']}x"] for v in ranked if v["viral"]]))
    for b in brands(an):
        o.append(f"<h2>{e(b['name'])} <span class=m>@{e(b['handle'])}</span></h2>")
        for k in PARTS:
            x = b["profile"][k]
            o.append(f"<h3>{k.title()}</h3><p>{e(x['summary'])}</p><ul class=m>"
                     + "".join(f"<li>{e(q)}</li>" for q in x.get("evidence", []))
                     + f"</ul><p class=m>Confidence: {e(x.get('confidence', 'not stated'))}</p>")
    if an.get("notes"):
        o.append("<h2>Limits of this data</h2><ul>" + "".join(f"<li>{e(x)}</li>" for x in an["notes"]) + "</ul>")
    return "\n".join(o) + FILTER + "</html>"


def cmd_report(a):
    an, ranked, t = load(a.analysis), load(a.ranked), load(a.tally)
    p = problems(an, ranked)
    if p:
        sys.exit("Not written. Fix these first:\n- " + "\n- ".join(p))
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(render(an, ranked, t))
    print(f"wrote {a.out}")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(required=True)
    def add(name, fn, *pos, out=True):
        s = sub.add_parser(name); s.set_defaults(fn=fn)
        for x in pos: s.add_argument(x)
        if out: s.add_argument("--out", required=True)
        return s
    s = add("fetch", cmd_fetch)
    s.add_argument("kind", choices=ACTORS); s.add_argument("targets", nargs="+")
    s.add_argument("--limit", type=int, default=40); s.add_argument("--transcript", action="store_true")
    s.add_argument("--max-usd", type=float, default=2)
    add("schema", cmd_schema, out=False).add_argument("kind", choices=ACTORS)
    add("import", cmd_import, "file")
    s = add("rank", cmd_rank, "file")
    s.add_argument("--mult", type=float, default=5); s.add_argument("--floor", type=int, default=100_000)
    s.add_argument("--min-videos", type=int, default=1, help="drop creators with fewer videos (use 8 for the niche)")
    add("tally", cmd_tally, "ranked", "labels")
    add("report", cmd_report, "analysis", "ranked", "tally")
    a = ap.parse_args(); a.fn(a)


if __name__ == "__main__":
    main()
