import json
import tempfile
import unittest
from pathlib import Path
from rank import author_score, featured_count, rerank


class MockModel:
    model_name = "mock-specter2"

    def __init__(self):
        self.calls = 0

    def encode(self, texts, normalize_embeddings=True):
        self.calls += 1
        return [[1.0, 0.0] if "halo" in t else [0.0, 1.0] for t in texts]


def paper(i, t, author="A Scientist", **extra):
    return {
        "id": i,
        "title": t,
        "abstract": t,
        "authors": [author],
        "topic_score": 8,
        "novelty_score": 8,
        "usefulness_score": 8,
        **extra,
    }


class RankingTests(unittest.TestCase):
    def test_cold_start(self):
        p = paper("1", "halo")
        res = rerank({"papers": [p]}, [], {}, [], allow_model_load=False)
        self.assertAlmostEqual(res["papers"][0]["score"], 7.4)
        self.assertEqual(res["papers"][0]["editorial_tier"], "featured")
        self.assertEqual(res["top_recommendations"], ["1"])

    def test_follow(self):
        self.assertGreater(author_score(paper("1", "halo"), [], [], {"a scientist"}), 5)

    def test_embeddings_and_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "emb.json"
            model = MockModel()
            p = [paper("1", "halo"), paper("2", "star")]
            r = rerank({"papers": p}, [paper("3", "halo")], {"3": 1}, [], model=model, cache_path=cache)
            self.assertEqual(r["papers"][0]["id"], "1")
            self.assertEqual(model.calls, 1)
            self.assertIn("SPECTER2", r["ranking_method"])
            # Second run with same cache performs zero encoding calls!
            r2 = rerank(
                {"papers": [paper("1", "halo"), paper("2", "star")]},
                [paper("3", "halo")],
                {"3": 1},
                [],
                model=model,
                cache_path=cache,
            )
            self.assertEqual(model.calls, 1)
            self.assertEqual(r2["papers"][0]["id"], "1")

    def test_fractional_featured_and_cross_field_parity(self):
        papers = [paper(f"2612.{10000+i}", "halo", topic_score=8, novelty_score=7, usefulness_score=7) for i in range(25)]
        papers.append(
            paper(
                "2612.20000",
                "breakthrough exoplanet",
                topic_score=2,
                novelty_score=9.5,
                usefulness_score=5,
                accessibility_score=9.5,
            )
        )
        res = rerank({"papers": papers}, [], {}, [], allow_model_load=False)
        self.assertEqual(featured_count(26), 2)
        self.assertEqual(len(res["top_recommendations"]), 2)
        self.assertEqual(res["papers"][0]["id"], "2612.20000")
        self.assertEqual(res["papers"][0]["editorial_tier"], "featured")
        self.assertEqual(sum(x["editorial_tier"] == "featured" for x in res["papers"]), 2)


if __name__ == "__main__":
    unittest.main()
