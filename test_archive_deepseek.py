import json
import tempfile
import unittest
from pathlib import Path
from archive_deepseek import archive_report

class ArchiveReplacementTest(unittest.TestCase):
    def test_latest_only_and_reset(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            index=root/"deepseek"/"index.json"
            index.parent.mkdir()
            index.write_text(json.dumps({"version":1,"reports":[],"cleared_through_run_id":10}))
            def add(run,model="deepseek-flash",date="2026-11-25"):
                r={"date":date,"model":model,"provider":"deepseek","alternative":True,
                   "source":"https://arxiv.org/list/astro-ph/new",
                   "coverage":{"scope":"standard","screened_records":0,"collected_records":0,"excluded_by_scope":0,"mode":"archived-announcement"},
                   "summary":"No relevant papers selected.","highlights":[],"ranking_method":"Test","top_recommendations":[],"papers":[]}
                archive_report(root,r,date,model,run)
            def ids():
                return {x["run_id"] for x in json.loads(index.read_text())["reports"]}
            add(9)
            self.assertEqual(ids(),set())
            add(12)
            add(13,"deepseek-v4-pro")
            add(14,date="2026-11-26")
            add(15)
            self.assertEqual(ids(),{13,14,15})
            add(11)
            add(15)
            self.assertEqual(ids(),{13,14,15})
            self.assertTrue((root/"deepseek/2026-11-25/deepseek-flash/12.json").exists())

    def test_fractional_featured_archive(self):
        from deepseek_digest import contract_hash
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            index=root/"deepseek"/"index.json"
            index.parent.mkdir()
            index.write_text(json.dumps({"version":1,"reports":[]}))
            papers=[{"id":f"2611.{10000+i}","title":"Original title","abstract":"Original abstract","authors":["A. Author"],"source":f"https://arxiv.org/abs/2611.{10000+i}","section":"Cosmology & Galaxies","score":8,"narrative":"Scientific evidence and cosmological interpretation.","evidence_level":"Abstract only","editorial_tier":"featured" if i<2 else "high"} for i in range(21)]
            report={"date":"2026-11-25","model":"deepseek-flash","provider":"deepseek","alternative":True,"source":"https://arxiv.org/list/astro-ph/new","coverage":{"scope":"standard","screened_records":21,"collected_records":21,"excluded_by_scope":0,"mode":"archived-announcement","editorial_version":"1.0","editorial_sha256":contract_hash(),"featured_fraction":0.05,"featured_count":2},"summary":"21 selected papers.","highlights":[{"text":"Scientific advances in cosmological inference","paper_ids":[papers[0]["id"]]}],"ranking_method":"Test","top_recommendations":[p["id"] for p in papers[:2]],"papers":papers}
            archive_report(root,report,report["date"],report["model"],20)
            report["coverage"]["featured_count"]=3
            with self.assertRaisesRegex(ValueError,"Invalid featured fraction/count"):
                archive_report(root,report,report["date"],report["model"],21)
