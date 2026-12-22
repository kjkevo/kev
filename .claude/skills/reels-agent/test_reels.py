"""Run: python3 .claude/skills/reels-agent/test_reels.py   (made-up data, no network)"""
import copy, os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import reels


def vid(i, user="a", plays=1000, **k):
    return reels.normalize({"url": f"https://www.instagram.com/reel/X{i}/", "username": user, "plays": plays, "caption": f"caption {i}", **k})


class T(unittest.TestCase):
    def test_normalize(self):
        v = reels.normalize({"url": "https://www.instagram.com/reel/Ab-1/", "ownerUsername": "Bob", "videoPlayCount": 5, "likesCount": -1})
        self.assertEqual((v["id"], v["username"], v["plays"]), ("Ab-1", "bob", 5))
        self.assertEqual(vid(1, plays="1,200")["plays"], 1200)
        self.assertIsNone(reels.normalize({"error": "not_found"}))
        self.assertEqual(reels.clean_handle("https://www.instagram.com/Bob/?x=1"), "bob")

    def test_rank_ignores_pinned_in_median(self):
        vs = [vid(i) for i in range(3)] + [vid(9, plays=200_000)] + [vid(20 + i, plays=900_000, pinned="true") for i in range(5)]
        r = {v["id"]: v for v in reels.rank(vs, 5, 100_000)}
        self.assertEqual(r["X9"]["median"], 1000)
        self.assertTrue(r["X9"]["viral"])
        self.assertFalse(r["X0"]["viral"])

    def test_tally_prefers_rate_and_shrinks_small_samples(self):
        vs, labels = [], {}
        def add(n, viral, topic):
            for k in range(n):
                v = vid(len(vs)); v["viral"] = k < viral; vs.append(v)
                labels[v["id"]] = {"subtopic": topic, "format": "f"}
        add(100, 12, "common"); add(20, 10, "strong"); add(1, 1, "fluke")
        self.assertEqual([r["name"] for r in reels.tally(vs, labels)["subtopics"]], ["strong", "fluke", "common"])
        labels.popitem()
        with self.assertRaises(SystemExit): reels.tally(vs, labels)

    def analysis(self):
        S, F = [f"s{i}" for i in range(5)], [f"<f{i}>" for i in range(6)]
        return {"handle": "x", "profile": {k: {"summary": "s", "evidence": ["<script>"]} for k in reels.PARTS},
                "creators": [{"username": "a", "followers": 10, "why": "w"}], "subtopics": S, "formats": F, "notes": ["n"],
                "ideas": [{"subtopic": s, "format": f, "hook": f"{s} {f} a hook here", "on_screen": "o", "idea": "i", "beats": ["b"],
                           "cta": "c", "why": "w", "inspired_by": "https://www.instagram.com/reel/X0/"} for s in S for f in F]}

    def test_report_checks(self):
        ranked = reels.rank([vid(0, plays=10**6), vid(1), vid(2)], 5, 1000)
        an = self.analysis()
        self.assertEqual(reels.problems(an, ranked), [])
        t = reels.tally(ranked, {v["id"]: {"subtopic": "s0", "format": "<f0>"} for v in ranked})
        page = reels.render(an, ranked, t)
        self.assertEqual(page.count("<details "), 30)
        self.assertIn("&lt;script&gt;", page)
        self.assertEqual(page.count("<script>"), 1)  # only our own
        for change, expect in [
            (lambda i: i.pop(), "no idea for"),
            (lambda i: i[1].update(hook=i[0]["hook"]), "same hook"),
            (lambda i: i[1].update(hook=i[0]["hook"] + " again"), "both open with"),
            (lambda i: i[0].update(hook="w " * 21), "limit is 20"),
            (lambda i: i[0].update(inspired_by="https://made.up"), "not a fetched video"),
        ]:
            bad = copy.deepcopy(an); change(bad["ideas"])
            self.assertTrue(any(expect in p for p in reels.problems(bad, ranked)), expect)
        ranked[0]["transcript"] = "ok, this is the exact line they said!"
        an["ideas"][0]["hook"] = "This is the exact line they said"
        self.assertTrue(any("copied" in p for p in reels.problems(an, ranked)))


if __name__ == "__main__":
    unittest.main()
