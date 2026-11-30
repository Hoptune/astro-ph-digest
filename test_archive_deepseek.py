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
