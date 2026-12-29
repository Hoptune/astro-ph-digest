import json
import tempfile
import unittest
from pathlib import Path
from deepseek_digest import EDITORIAL_VERSION, FEATURED_FRACTION, SECTIONS, contract_hash
from digest_tools import render_markdown, validate_canonical_report, validate_pr_submission


class DigestToolsTests(unittest.TestCase):
    def setUp(self):
        self.meta = {
            "date": "2026-12-25",
            "source": "https://arxiv.org/list/astro-ph/new",
            "mode": "archived-announcement",
            "screened_records": 2,
        }
        self.in_scope = [
            {
                "id": "2612.00001",
                "title": "Galaxy-halo connection at high redshift",
                "authors": ["Alice Smith", "Bob Jones"],
                "abstract": "We measure the stellar-to-halo mass relation.",
                "arxiv_comments": "14 pages, accepted by ApJ",
                "source": "https://arxiv.org/abs/2612.00001",
                "kind": "new",
            },
            {
                "id": "2612.00002",
                "title": "A striking exoplanet atmosphere discovery",
                "authors": ["Carol Lee"],
                "abstract": "We detect a surprising chemical signature.",
                "arxiv_comments": "",
                "source": "https://arxiv.org/abs/2612.00002",
                "kind": "cross-list",
            },
        ]

    def _valid_report(self):
        papers = [
            {
                **self.in_scope[0],
                "section": SECTIONS[0],
                "topics": ["galaxy-halo connection"],
                "topic_score": 9,
                "novelty_score": 8,
                "usefulness_score": 9,
                "score": 8.1,
                "editorial_tier": "featured",
                "summary": "A concise scientific brief on the galaxy-halo connection.",
                "narrative": "Paragraph one on motivation and data.\n\nParagraph two on quantitative findings.\n\nParagraph three on implications.",
                "evidence_level": "Full-text review via official arXiv HTML.",
            },
            {
                **self.in_scope[1],
                "section": SECTIONS[2],
                "topics": ["exoplanets"],
                "topic_score": 3,
                "novelty_score": 9,
                "usefulness_score": 5,
                "accessibility_score": 9,
                "score": 8.2,
                "editorial_tier": "high",
                "summary": "A clear cross-field breakthrough on exoplanet atmospheres.",
                "narrative": "Paragraph one on the discovery.\n\nParagraph two on why it matters broadly.",
                "evidence_level": "Based on the arXiv abstract; full text not independently reviewed.",
            },
        ]
        papers.sort(key=lambda p: (-p["score"], p["id"]))
        papers[0]["editorial_tier"] = "featured"
        papers[1]["editorial_tier"] = "high"
        return {
            "date": "2026-12-25",
            "source": "https://arxiv.org/list/astro-ph/new",
            "provider": "antigravity",
            "coverage": {
                "scope": "standard",
                "collected_records": 2,
                "excluded_by_scope": 0,
                "screened_records": 2,
                "mode": "archived-announcement",
                "editorial_version": EDITORIAL_VERSION,
                "editorial_sha256": contract_hash(),
                "featured_fraction": FEATURED_FRACTION,
                "featured_count": 1,
            },
            "summary": "2 screened; 2 selected.",
            "highlights": [
                {"text": "Striking exoplanet chemical signature discovered in transit", "paper_ids": ["2612.00002"]},
                {"text": "High-redshift galaxy-halo relation measured with new data", "paper_ids": ["2612.00001"]},
            ],
            "ranking_method": "SPECTER2 hybrid",
            "top_recommendations": ["2612.00002"],
            "papers": papers,
        }

    def test_valid_canonical_report_passes_and_renders_markdown(self):
        rep = self._valid_report()
        diag = validate_canonical_report(self.meta, self.in_scope, rep)
        self.assertEqual(diag["accepted_narratives"], 2)
        md = render_markdown(rep)
        self.assertIn("# Astro-ph Digest — 2026-12-25", md)
        self.assertIn("★ Featured", md)

    def test_altered_title_or_comments_fails_closed(self):
        rep = self._valid_report()
        rep["papers"][0]["title"] = "Invented headline"
        with self.assertRaisesRegex(ValueError, "Title altered"):
            validate_canonical_report(self.meta, self.in_scope, rep)
        rep2 = self._valid_report()
        rep2["papers"][1]["arxiv_comments"] = "Fabricated comment"
        with self.assertRaisesRegex(ValueError, "arxiv_comments altered"):
            validate_canonical_report(self.meta, self.in_scope, rep2)

    def test_validate_pr_submission_gates(self):
        rep = self._valid_report()
        base_idx = {"dates": ["2026-12-24"]}
        pr_idx = {"dates": ["2026-12-25", "2026-12-24"], "providers": {"2026-12-25": "antigravity"}}
        diag = validate_pr_submission(
            "2026-12-25",
            ["reports/2026-12-25.json", "reports/index.json"],
            rep,
            pr_idx,
            base_idx,
            self.meta,
            self.in_scope,
        )
        self.assertEqual(diag["accepted_narratives"], 2)
        # Rejects any PR touching code or workflow files.
        with self.assertRaisesRegex(ValueError, "Disallowed"):
            validate_pr_submission(
                "2026-12-25",
                ["reports/2026-12-25.json", "reports/index.json", "app.js"],
                rep,
                pr_idx,
                base_idx,
                self.meta,
                self.in_scope,
            )
        # Rejects dropping historical dates from reports/index.json.
        with self.assertRaisesRegex(ValueError, "preserve all existing dates"):
            validate_pr_submission(
                "2026-12-25",
                ["reports/2026-12-25.json", "reports/index.json"],
                rep,
                {"dates": ["2026-12-25"], "providers": {"2026-12-25": "antigravity"}},
                base_idx,
                self.meta,
                self.in_scope,
            )
        # Rejects missing antigravity provider label.
        with self.assertRaisesRegex(ValueError, "label date as antigravity"):
            validate_pr_submission(
                "2026-12-25",
                ["reports/2026-12-25.json", "reports/index.json"],
                rep,
                {"dates": ["2026-12-25", "2026-12-24"]},
                base_idx,
                self.meta,
                self.in_scope,
            )


if __name__ == "__main__":
    unittest.main()
