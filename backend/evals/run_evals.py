"""Temporary probe on a scratch branch: real searches, no model calls."""
import json, re, time, unicodedata
from ddgs import DDGS
from ddgs.engines import ENGINES
NAMES = ["Victor Wembanyama", "Kam Jones", "Cooper Flagg", "Jalen Williams", "Jordan Pope", "Tucker DeVries", "Kasparas Jakucionis", "Hunter Sallis"]
def sq(t): return re.sub(r"[^a-z]", "", unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower())
for engine in [*ENGINES["text"], "auto"]:
    for name in NAMES:
        for q in (f"{name} scouting report strengths weaknesses", f"{name} wingspan NBA draft combine"):
            t = time.time()
            try: r = DDGS(timeout=8).text(q, backend=engine, max_results=8); err = ""
            except Exception as e: r, err = [], repr(e)[:90]
            hit = [x for x in r if sq(name) in sq(x["title"] + " " + x["body"] + " " + x["href"])]
            print("PROBE", json.dumps({"e": engine, "q": q, "n": len(r), "hit": len(hit), "s": round(time.time() - t, 1), "err": err}))
            if "wingspan" in q:
                for x in hit:
                    for s in re.split(r"(?<=[.!?])\s+|\s·\s| \.\.\. |…", x["body"]):
                        if "wingspan" in s.lower(): print("WING", engine, "|", name, "|", x["href"][:80], "|", x["title"][:70], "|", s[:230])
            time.sleep(1.2)
