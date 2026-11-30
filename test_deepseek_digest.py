import json
import tempfile
import unittest
from pathlib import Path
from deepseek_digest import generate, merge_decisions, validate_highlights, load_batch, CATEGORIES, SECTIONS, ProviderFailure, screen_chunk, select_scope

class AlternativeTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.date="2026-11-26"
        self.base=self.root/"ingest"/self.date
        self.base.mkdir(parents=True)
        self.p={"id":"2611.12345","title":"Original title","authors":["A. Author"],"abstract":"Original abstract","subjects":"astro-ph.CO","kind":"new","listings":[{"category":"astro-ph","kind":"new"}],"source":"https://arxiv.org/abs/2611.12345"}
        self.m={"date":self.date,"source_policy":"official arXiv only","complete_astro_ph":True,"paper_count":1,"files":["ingest/"+self.date+"/papers-01.jsonl"],"listings":[{"category":c,"url":"https://arxiv.org/list/"+c+"/new"} for c in CATEGORIES]}
        (self.base/"manifest.json").write_text(json.dumps(self.m))
        (self.base/"papers-01.jsonl").write_text(json.dumps(self.p)+"\n")
    def tearDown(self):
        self.tmp.cleanup()
    def test_generate_preserves_metadata(self):
        def ask(task,data):
            if "decisions" in task:
                return {"decisions":[{"id":self.p["id"],"include":True,"section":SECTIONS[0],"topics":["cosmology"],"topic_score":8,"novelty_score":7,"usefulness_score":9,"narrative":"A scientific sentence about cosmology. "*12,"title":"Fabricated title"}]}
            return {"highlights":[{"text":"Cosmology","paper_ids":[self.p["id"]]}]}
        r=generate(self.root,self.date,"deepseek-flash",ask)
        self.assertEqual(r["papers"][0]["title"],self.p["title"])
        self.assertEqual(r["papers"][0]["abstract"],self.p["abstract"])
        self.assertEqual(r["papers"][0]["authors"],self.p["authors"])
        self.assertTrue(r["alternative"])
        self.assertEqual(r["coverage"]["screened_records"],1)
    def test_bad_count(self):
        self.m["paper_count"]=2
        (self.base/"manifest.json").write_text(json.dumps(self.m))
        with self.assertRaises(ValueError):
            load_batch(self.root,self.date)
    def test_missing_date(self):
        with self.assertRaises(FileNotFoundError):
            load_batch(self.root,"2026-11-25")
    def test_incomplete_decisions(self):
        with self.assertRaises(ValueError):
            merge_decisions([self.p],{"decisions":[]})
    def test_fabricated_id(self):
        with self.assertRaises(ValueError):
            merge_decisions([self.p],{"decisions":[{"id":"fake","include":False}]})
    def test_bad_highlight(self):
        with self.assertRaises(ValueError):
            validate_highlights({"highlights":[{"text":"test","paper_ids":["fake"]}]},[self.p])

    def test_historical_coverage_is_explicit(self):
        self.m.update(coverage_mode="historical-recent",complete_astro_ph=False,complete_recent_astro_ph=True,coverage_limitation="Replacement coverage not guaranteed.")
        for row in self.m["listings"]:
            row.update(date=self.date,listing_type="recent")
        (self.base/"manifest.json").write_text(json.dumps(self.m))
        self.p["listings"]=[{"category":"astro-ph","kind":"recent-list"}]
        (self.base/"papers-01.jsonl").write_text(json.dumps(self.p)+"\n")
        r=generate(self.root,self.date,"deepseek-flash",lambda task,data:{"decisions":[{"id":self.p["id"],"include":False}]})
        self.assertEqual(r["coverage"]["mode"],"historical-recent")
        self.assertIn("Replacement coverage not guaranteed.",r["summary"])
        self.assertTrue(r["source"].endswith("/recent"))
        self.m["complete_recent_astro_ph"]=False
        (self.base/"manifest.json").write_text(json.dumps(self.m))
        with self.assertRaises(ValueError):
            load_batch(self.root,self.date)

    def test_schema_retry_recovers(self):
        calls=[]
        def ask(task,data):
            calls.append(data)
            return {"decisions":[]} if len(calls)==1 else {"decisions":[{"id":self.p["id"],"include":False}]}
        self.assertEqual(screen_chunk([self.p],ask,0),[])
        self.assertEqual(len(calls),2)

    def test_split_invalid_batch_preserves_all_ids(self):
        second={**self.p,"id":"2611.12346"}
        calls=[]
        def ask(task,data):
            calls.append([p["id"] for p in data])
            if len(data)>1:
                return {"decisions":[]}
            return {"decisions":[{"id":data[0]["id"],"include":False}]}
        self.assertEqual(screen_chunk([self.p,second],ask,60),[])
        self.assertEqual(calls,[[self.p["id"],second["id"]]]*3+[[self.p["id"]],[second["id"]]])

    def test_nonretryable_api_failure_not_split(self):
        calls=[]
        def ask(task,data):
            calls.append(data)
            raise ProviderFailure("http-402")
        with self.assertRaisesRegex(ProviderFailure,"records-61-62:http-402"):
            screen_chunk([self.p,{**self.p,"id":"2611.12346"}],ask,60)
        self.assertEqual(len(calls),1)

    def test_invalid_single_record_fails_closed(self):
        with self.assertRaisesRegex(ProviderFailure,"records-61-61:schema-validation"):
            screen_chunk([self.p],lambda task,data:{"decisions":[]},60)

    def test_scope_filters_aggregate_not_subcategories(self):
        def row(i,category,kind):
            return {"id":str(i),"listings":[{"category":category,"kind":kind}]}
        rows=[row(1,"astro-ph","new"),row(2,"astro-ph","cross-list"),row(3,"astro-ph","replacement"),row(4,"astro-ph.CO","new"),row(5,"gr-qc","new")]
        self.assertEqual([p["id"] for p in select_scope(rows,"new")],["1"])
        self.assertEqual([p["id"] for p in select_scope(rows,"standard")],["1","2"])
        self.assertEqual(select_scope(rows,"extended"),rows)
    def test_historical_scope_primary_proxy(self):
        rows=[{"id":"1","listings":[{"category":"astro-ph","kind":"recent-list"}],"recent_primary_category":"astro-ph.CO"},{"id":"2","listings":[{"category":"astro-ph","kind":"recent-list"}],"recent_primary_category":"gr-qc"},{"id":"3","listings":[{"category":"hep-ph","kind":"recent-list"}],"recent_primary_category":"hep-ph"}]
        self.assertEqual([p["id"] for p in select_scope(rows,"new",True)],["1"])
        self.assertEqual([p["id"] for p in select_scope(rows,"standard",True)],["1","2"])
        self.assertEqual(select_scope(rows,"extended",True),rows)
        rows[0].pop("recent_primary_category")
        with self.assertRaises(ValueError):
            select_scope(rows,"new",True)
