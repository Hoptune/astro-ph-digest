import json
import tempfile
import unittest
from pathlib import Path
from deepseek_digest import generate, validate_highlights, load_batch, CATEGORIES, SECTIONS, ProviderFailure, select_scope, editorial_contract, contract_hash, global_rank, validate_narratives, concise_highlights, validate_screening, stage_chunk, SCREEN_TASK, WRITE_TASK, validated_response, EditorialValidation, featured_count, compute_score

class AlternativeTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.date="2026-11-26"
        self.base=self.root/"ingest"/self.date
        self.base.mkdir(parents=True)
        self.p={"id":"2611.12345","title":"Original title","authors":["A. Author"],"abstract":"Original abstract","arxiv_comments":"12 pages, submitted to A&A","subjects":"astro-ph.CO","kind":"new","listings":[{"category":"astro-ph","kind":"new"}],"source":"https://arxiv.org/abs/2611.12345"}
        self.m={"date":self.date,"source_policy":"official arXiv only","complete_astro_ph":True,"paper_count":1,"files":["ingest/"+self.date+"/papers-01.jsonl"],"listings":[{"category":c,"url":"https://arxiv.org/list/"+c+"/new"} for c in CATEGORIES]}
        (self.base/"manifest.json").write_text(json.dumps(self.m))
        (self.base/"papers-01.jsonl").write_text(json.dumps(self.p)+"\n")
    def tearDown(self):
        self.tmp.cleanup()
    def test_generate_preserves_metadata(self):
        stages=[]
        def ask(task,data):
            stages.append(task.split(".",1)[0])
            pid=self.p["id"]
            if task.startswith("STAGE 1"):
                return {"screening":[{"id":pid,"include":True,"topic_score":8,"novelty_score":7,"usefulness_score":9,"rationale":"The method advances cosmological inference."}]}
            if task.startswith("STAGE 2"):
                return {"decisions":[{"id":pid,"include":True,"section":SECTIONS[0],"topics":["cosmology"],"topic_score":8,"novelty_score":7,"usefulness_score":9,"title":"Fabricated title"}]}
            if task.startswith("STAGE 3"):
                return {"narratives":[{"id":pid,"narrative":"A scientific sentence about cosmology. "*12,"depth_note":"The abstract supplies limited methodological details."}]}
            return {"highlights":[{"text":"A new method for cosmological inference","paper_ids":[pid]}]}
        r=generate(self.root,self.date,"deepseek-flash",ask)
        self.assertEqual(r["papers"][0]["title"],self.p["title"])
        self.assertEqual(r["papers"][0]["abstract"],self.p["abstract"])
        self.assertEqual(r["papers"][0]["arxiv_comments"],self.p["arxiv_comments"])
        self.assertTrue(r["papers"][0]["evidence_level"])
        self.assertEqual(r["papers"][0]["authors"],self.p["authors"])
        self.assertTrue(r["alternative"])
        self.assertEqual(r["coverage"]["screened_records"],1)
        self.assertEqual(r["coverage"]["editorial_version"],"2.0")
        self.assertEqual(r["coverage"]["editorial_sha256"],contract_hash())
        self.assertEqual(stages,["STAGE 1 SCREEN","STAGE 2 GLOBAL CALIBRATION","STAGE 3 WRITE","STAGE 4 HIGHLIGHTS"])
        self.assertEqual(r["papers"][0]["editorial_tier"],"featured")
        self.assertEqual(r["coverage"]["featured_fraction"],0.05)
        self.assertEqual(r["coverage"]["featured_count"],1)
        self.assertEqual(r["top_recommendations"],[self.p["id"]])
    def test_fractional_featured_tiers(self):
        for n, expected in ((0,0),(1,1),(20,1),(21,2),(40,2),(41,3),(52,3),(100,5),(113,6)):
            self.assertEqual(featured_count(n),expected)
            rows=[{**self.p,"id":f"2611.{i+10000}","source":f"https://arxiv.org/abs/2611.{i+10000}"} for i in range(n)]
            decisions=[{"id":p["id"],"include":True,"section":SECTIONS[0],"topics":["cosmology"],"topic_score":8,"novelty_score":8,"usefulness_score":8} for p in reversed(rows)]
            ranked=global_rank(rows,{"decisions":decisions})
            self.assertEqual(sum(p["editorial_tier"]=="featured" for p in ranked),expected)
            self.assertTrue(all(p["editorial_tier"]=="featured" for p in ranked[:expected]))
            self.assertTrue(all(p["editorial_tier"]=="standard" for p in ranked[expected:]))
    def test_cross_field_uncapped_parity(self):
        exo={**self.p,"id":"2611.20001","source":"https://arxiv.org/abs/2611.20001"}
        core={**self.p,"id":"2611.20002","source":"https://arxiv.org/abs/2611.20002"}
        ranked=global_rank([exo,core],{"decisions":[
            {"id":exo["id"],"include":True,"section":SECTIONS[2],"topics":["exoplanets"],"topic_score":3,"novelty_score":9.5,"usefulness_score":5,"accessibility_score":9.5},
            {"id":core["id"],"include":True,"section":SECTIONS[0],"topics":["cosmology"],"topic_score":8,"novelty_score":7,"usefulness_score":7},
        ]})
        self.assertEqual(ranked[0]["id"],exo["id"])
        self.assertAlmostEqual(ranked[0]["score"],round(0.55*9.5+0.25*9.5+0.20*5,2))
        self.assertEqual(ranked[0]["editorial_tier"],"featured")
        # Low novelty (<8) does not get cross-field boost.
        self.assertAlmostEqual(compute_score({"topic_score":3,"novelty_score":7,"usefulness_score":5,"accessibility_score":9}),round(0.6*3+0.1*7+0.1*5+1,2))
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
            global_rank([self.p],{"decisions":[]})
    def test_fabricated_id(self):
        with self.assertRaises(ValueError):
            global_rank([self.p],{"decisions":[{"id":"fake","include":False}]})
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
        r=generate(self.root,self.date,"deepseek-flash",lambda task,data:({"screening":[{"id":self.p["id"],"include":False,"topic_score":2,"novelty_score":3,"usefulness_score":1,"rationale":"No relevant scientific result."}]} if task.startswith("STAGE 1") else {"decisions":[{"id":self.p["id"],"include":False}]}))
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
            return {"screening":[]} if len(calls)==1 else {"screening":[{"id":self.p["id"],"include":False,"topic_score":2,"novelty_score":3,"usefulness_score":1,"rationale":"Not relevant to astrophysics priorities."}]}
        res=stage_chunk([self.p],ask,SCREEN_TASK,[self.p],validate_screening,"screen-1-1")
        self.assertEqual(len(res),1)
        self.assertEqual(len(calls),2)

    def test_nonretryable_api_failure_not_split(self):
        calls=[]
        def ask(task,data):
            calls.append(data)
            raise ProviderFailure("http-402")
        with self.assertRaisesRegex(ProviderFailure,"screen-1-2:http-402"):
            stage_chunk([self.p,{**self.p,"id":"2611.12346"}],ask,SCREEN_TASK,[self.p,{**self.p,"id":"2611.12346"}],validate_screening,"screen-1-2")
        self.assertEqual(len(calls),1)

    def test_invalid_single_record_fails_closed(self):
        with self.assertRaisesRegex(ProviderFailure,"screen-1-1:schema-validation"):
            stage_chunk([self.p],lambda task,data:{"screening":[]},SCREEN_TASK,[self.p],validate_screening,"screen-1-1")

    def test_fixed_scope_filters_aggregate_not_subcategories(self):
        def row(i,category,kind):
            return {"id":str(i),"listings":[{"category":category,"kind":kind}]}
        rows=[row(1,"astro-ph","new"),row(2,"astro-ph","cross-list"),row(3,"astro-ph","replacement"),row(4,"astro-ph.CO","new"),row(5,"gr-qc","new")]
        self.assertEqual([p["id"] for p in select_scope(rows)],["1","2"])

    def test_fixed_historical_scope(self):
        rows=[{"id":"1","listings":[{"category":"astro-ph","kind":"recent-list"}]},{"id":"2","listings":[{"category":"astro-ph","kind":"recent-list"}]},{"id":"3","listings":[{"category":"hep-ph","kind":"recent-list"}]}]
        self.assertEqual([p["id"] for p in select_scope(rows,True)],["1","2"])

    def test_shared_contract_is_present_and_scoped(self):
        contract=editorial_contract()
        self.assertIn("Stage 2",contract)
        self.assertIn("250–450",contract)
        self.assertNotIn("Hoptune/astro-ph-feedback",contract)
        self.assertEqual(len(contract_hash()),64)

    def test_global_rank_can_recover_initial_exclusions(self):
        rows=[self.p,{**self.p,"id":"2611.12346"}]
        def item(p,score):
            return {"id":p["id"],"include":True,"section":SECTIONS[0],"topics":["cosmology"],"topic_score":score,"novelty_score":8,"usefulness_score":8}
        ranked=global_rank(rows,{"decisions":[item(rows[0],7),item(rows[1],10)]})
        self.assertEqual([p["id"] for p in ranked],["2611.12346","2611.12345"])
        with self.assertRaises(ValueError):
            global_rank(rows,{"decisions":[item(rows[0],7),item(rows[0],7)]})

    def test_writing_and_highlight_validation(self):
        paper={**self.p,"editorial_tier":"featured"}
        text="A scientific sentence about cosmology. "*12
        self.assertEqual(len(validate_narratives([paper],{"narratives":[{"id":paper["id"],"narrative":text}]})),1)
        self.assertEqual(len(validate_narratives([paper],{"narratives":[{"id":paper["id"],"narrative":text+" S_8","depth_note":"The abstract supplies limited methodological details."}]})),1)
        self.assertEqual(len(validate_narratives([paper],{"narratives":[{"id":paper["id"],"narrative":text,"depth_note":"The abstract supplies limited methodological details."}]})),1)
        with self.assertRaises(ValueError):
            concise_highlights({"highlights":[{"text":"Long highlight "*20,"paper_ids":[paper["id"]]}]},[paper])

    def test_staged_screening_splits_invalid_response(self):
        rows=[self.p,{**self.p,"id":"2611.12346"}]
        def ask(task,data):
            if len(data)>1: return {"screening":[]}
            return {"screening":[{"id":data[0]["id"],"include":False,"topic_score":2,"novelty_score":3,"usefulness_score":1,"rationale":"No relevant scientific result."}]}
        result=stage_chunk(rows,ask,SCREEN_TASK,rows,validate_screening,"test-stage")
        self.assertEqual([x["id"] for x in result],[p["id"] for p in rows])

    def test_narrative_repair_uses_specific_feedback_and_original_id(self):
        p={**self.p,"editorial_tier":"high"}
        calls=[]
        def ask(task,data):
            calls.append(task)
            if len(calls)==1:
                return {"narratives":[{"id":p["id"],"narrative":"TBD"}]}
            self.assertIn("missing-narrative",task)
            self.assertIn(p["id"],task)
            return {"narratives":[{"id":p["id"],"narrative":"The method constrains S_8."}]}
        result=validated_response(ask,WRITE_TASK,[p],lambda value:validate_narratives([p],value),"write-7")
        self.assertEqual(len(calls),2)
        self.assertEqual(result[0]["narrative"],"The method constrains S_8.")

    def test_narrative_editorial_targets_are_advisory(self):
        for tier in ("featured","high","standard"):
            p={**self.p,"editorial_tier":tier}
            for n in (5,25,120,520):
                story="word "*n
                result=validate_narratives([p],{"narratives":[{"id":p["id"],"narrative":story,"depth_note":None}]})
                self.assertEqual(result[0]["narrative"],story.strip())
                self.assertEqual(result[0]["depth_note"],"")
            for story in ("",None,"TBD","N/A","placeholder"):
                with self.assertRaises(EditorialValidation) as err:
                    validate_narratives([p],{"narratives":[{"id":p["id"],"narrative":story}]})
                self.assertEqual(err.exception.code,"missing-narrative")

    def test_narrative_failure_reports_safe_code(self):
        p={**self.p,"editorial_tier":"high"}
        with self.assertRaisesRegex(ProviderFailure,r"write-7:missing-narrative:2611\.12345"):
            validated_response(lambda task,data:{"narratives":[{"id":p["id"],"narrative":None}]},WRITE_TASK,[p],lambda value:validate_narratives([p],value),"write-7")

    def test_failed_writing_resumes_screening_and_ranking(self):
        path=self.root/"checkpoint"/"stages.json"
        calls=[]
        pid=self.p["id"]
        def ask(task,data):
            calls.append(task[:7])
            if task.startswith("STAGE 1"):
                return {"screening":[{"id":pid,"include":True,"topic_score":8,"novelty_score":7,"usefulness_score":9,"rationale":"The method advances cosmological inference."}]}
            if task.startswith("STAGE 2"):
                return {"decisions":[{"id":pid,"include":True,"section":SECTIONS[0],"topics":["cosmology"],"topic_score":8,"novelty_score":7,"usefulness_score":9}]}
            raise ProviderFailure("http-402")
        with self.assertRaises(ProviderFailure):
            generate(self.root,self.date,"deepseek-flash",ask,checkpoint_path=path)
        self.assertEqual(calls,["STAGE 1","STAGE 2","STAGE 3"])
        self.assertTrue(path.is_file())
        self.assertEqual(len(json.loads(path.read_text())["entries"]),2)
        calls.clear()
        def finish(task,data):
            calls.append(task[:7])
            if task.startswith("STAGE 3"):
                return {"narratives":[{"id":pid,"narrative":"A scientific sentence about cosmology. "*12,"depth_note":"The abstract supplies limited methodological details."}]}
            if task.startswith("STAGE 4"):
                return {"highlights":[{"text":"A new method for cosmological inference","paper_ids":[pid]}]}
            self.fail("Repaid for an already validated stage")
        result=generate(self.root,self.date,"deepseek-flash",finish,checkpoint_path=path)
        self.assertEqual(calls,["STAGE 3","STAGE 4"])
        self.assertEqual(result["papers"][0]["id"],pid)
        self.assertEqual(len(json.loads(path.read_text())["entries"]),4)
        calls.clear()
        with self.assertRaises(ProviderFailure):
            generate(self.root,self.date,"deepseek-v4-pro",ask,checkpoint_path=path)
        self.assertEqual(calls,["STAGE 1","STAGE 2","STAGE 3"])

    def test_checkpoint_does_not_reuse_invalid_payload(self):
        from deepseek_digest import Checkpoint, checkpointed_response
        path=self.root/"stages.json"
        identity={"model":"deepseek-flash","input":"test"}
        cp=Checkpoint(path,identity)
        cp.store(cp.key(SCREEN_TASK,[self.p]),{"screening":[]})
        calls=[]
        def ask(task,data):
            calls.append(task)
            return {"screening":[{"id":self.p["id"],"include":False,"topic_score":2,"novelty_score":3,"usefulness_score":1,"rationale":"No relevant scientific result."}]}
        result=checkpointed_response(ask,SCREEN_TASK,[self.p],lambda value:validate_screening([self.p],value),"screen-1",Checkpoint(path,identity))
        self.assertEqual(len(calls),1)
        self.assertEqual(result[0]["id"],self.p["id"])
        self.assertFalse(Checkpoint(path,{"model":"deepseek-v4-pro"}).entries)

    def test_writing_repairs_only_invalid_paper(self):
        from deepseek_digest import write_chunk, Checkpoint
        rows=[{**self.p,"editorial_tier":"high"},
              {**self.p,"id":"2611.12346","editorial_tier":"high"}]
        story="A scientific sentence about cosmology. "*12
        calls=[]
        def ask(task,data):
            calls.append([p["id"] for p in data])
            return {"narratives":[{"id":p["id"],"narrative":"TBD" if len(data)>1 and p==rows[1] else story,
                     "depth_note":""} for p in data]}
        path=self.root/"individual.json"
        result=write_chunk(rows,ask,rows,"write-test",Checkpoint(path,{"test":1}))
        self.assertEqual(calls,[[p["id"] for p in rows],[rows[1]["id"]]])
        self.assertEqual([p["id"] for p in result],[p["id"] for p in rows])
        calls.clear()
        write_chunk(rows,ask,rows,"write-test",Checkpoint(path,{"test":1}))
        self.assertEqual(calls,[])

    def test_writing_does_not_split_rate_limit(self):
        from deepseek_digest import write_chunk
        rows=[{**self.p,"editorial_tier":"high"},
              {**self.p,"id":"2611.12346","editorial_tier":"high"}]
        calls=[]
        def ask(task,data):
            calls.append(data)
            raise ProviderFailure("http-429",True)
        with self.assertRaises(ProviderFailure):
            write_chunk(rows,ask,rows,"write-test")
        self.assertEqual(len(calls),1)

    def test_legacy_collection_ignores_non_astro_ph_only_records(self):
        other={**self.p,"id":"2611.12346","source":"https://arxiv.org/abs/2611.12346","listings":[{"category":"hep-ph","kind":"new"}]}
        self.m["paper_count"]=2
        (self.base/"manifest.json").write_text(json.dumps(self.m))
        (self.base/"papers-01.jsonl").write_text(json.dumps(self.p)+"\n"+json.dumps(other)+"\n")
        manifest,rows=load_batch(self.root,self.date)
        self.assertEqual(manifest["paper_count"],2)
        self.assertEqual([p["id"] for p in rows],[self.p["id"]])

    def test_shared_writing_targets_and_diagnostics(self):
        from deepseek_digest import writing_input, narrative_diagnostics
        rows=[]
        for tier,n,expected,target in (("featured",230,[250,450],350),("high",140,[100,180],140),("standard",110,[50,100],75)):
            p={**self.p,"section":SECTIONS[0],"topics":["cosmology"],"score":8,"editorial_tier":tier}
            payload=writing_input(p)
            self.assertEqual(payload["recommended_words"],expected)
            self.assertEqual(payload["target_words"],target)
            rows.append({**p,"narrative":"word "*n,"depth_note":""})
        d=narrative_diagnostics(rows)
        self.assertEqual(d["accepted_narratives"],3)
        self.assertEqual(d["tiers"]["featured"]["below_range"],1)
        self.assertEqual(d["tiers"]["high"]["within_range"],1)
        self.assertEqual(d["tiers"]["standard"]["above_range"],1)
        self.assertEqual(d["tiers"]["high"]["median_words"],140)
        self.assertEqual(d["advisories"]["missing_depth_note"],1)
        self.assertEqual(d["advisories"]["paragraph_structure"],1)
        self.assertEqual(narrative_diagnostics([])["tiers"]["featured"]["median_words"],None)

    def test_narrative_validation_does_not_emit_advisories(self):
        from contextlib import redirect_stdout
        from io import StringIO
        p={**self.p,"editorial_tier":"featured"}
        output=StringIO()
        with redirect_stdout(output):
            result=validate_narratives([p],{"narratives":[{"id":p["id"],"narrative":"A new estimate of S_8."}]})
        self.assertEqual(len(result),1)
        self.assertEqual(output.getvalue(),"")

    def test_stage_selective_thinking_settings(self):
        from deepseek_digest import stage_api_settings, SCREEN_TASK, RANK_TASK, WRITE_TASK, HIGHLIGHT_TASK
        for task in (RANK_TASK, WRITE_TASK):
            for suffix in ("", "\nVALIDATION REPAIR: missing-narrative"):
                settings=stage_api_settings(task+suffix)
                self.assertEqual(settings["thinking"],{"type":"enabled"})
                self.assertEqual(settings["reasoning_effort"],"high")
                self.assertEqual(settings["max_tokens"],32768)
        for task in (SCREEN_TASK,HIGHLIGHT_TASK):
            settings=stage_api_settings(task)
            self.assertEqual(settings["thinking"],{"type":"disabled"})
            self.assertNotIn("reasoning_effort",settings)
            self.assertEqual(settings["max_tokens"],12000)
