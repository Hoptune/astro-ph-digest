import unittest
import tempfile
import json
from pathlib import Path
from unittest.mock import patch
import recover_arxiv_date
from recover_arxiv_date import parse_recent

def page(count="1",date="Wed, 25 Nov 2026"):
    return f"""<h3>{date} (showing {count} of 1 entries )</h3>
    <dl><dt><a href="/abs/2611.12345">arXiv</a></dt><dd>
    <div class="list-title">Title: Original paper</div>
    <div class="list-authors"><a>A. Author</a></div>
    <div class="list-subjects">Subjects: astro-ph.CO</div></dd></dl>
    <h3>Thu, 26 Nov 2026 (showing 1 of 1 entries )</h3>
    <dl><dt><a href="/abs/2611.12346">arXiv</a></dt><dd></dd></dl>""".encode()

class RecoveryTest(unittest.TestCase):
    def parse(self,raw,date="2026-11-25"):
        return parse_recent("astro-ph","https://arxiv.org/list/astro-ph/recent",raw,None,date)
    def test_exact_date(self):
        rows,info=self.parse(page())
        self.assertEqual([r["id"] for r in rows],["2611.12345"])
        self.assertEqual(rows[0]["kind"],"recent-list")
        self.assertEqual(info["count"],1)
    def test_missing_date(self):
        with self.assertRaises(ValueError):
            self.parse(page(),"2026-11-24")
    def test_truncated(self):
        with self.assertRaises(ValueError):
            self.parse(page("0"))
    def test_inventory_mismatch(self):
        with self.assertRaises(ValueError):
            self.parse(page().replace(b'2611.12345',b'bad'))

    def test_recover_only_aggregate_abstracts(self):
        calls=[]
        def request(url):
            calls.append(url)
            return b"fixture",None
        def parse(cat,url,raw,http_date,date):
            ids=["2611.12345"] if cat=="astro-ph" else ["2611.12345","2611.12346"]
            return [{"id":pid,"kind":"recent-list","source":"https://arxiv.org/abs/"+pid} for pid in ids],{"category":cat,"count":len(ids)}
        with tempfile.TemporaryDirectory() as tmp, patch.object(recover_arxiv_date,"request",side_effect=request), patch.object(recover_arxiv_date,"parse_recent",side_effect=parse), patch.object(recover_arxiv_date.time,"sleep"), patch.object(recover_arxiv_date,"official_abstract",return_value={"title":"Example","authors":["A. Author"],"abstract":"An abstract.","subjects":"astro-ph.CO"}) as abstract:
            recover_arxiv_date.collect(Path(tmp),"2026-11-25")
            m=json.loads((Path(tmp)/"ingest/2026-11-25/manifest.json").read_text())
            self.assertEqual(m["paper_count"],1)
            self.assertEqual(m["collection_scope"],"astro-ph-aggregate-only")
            abstract.assert_called_once_with("2611.12345")
        self.assertEqual(calls,["https://arxiv.org/list/"+cat+"/recent?skip=0&show=2000" for cat in recover_arxiv_date.CATEGORIES])
        self.assertEqual(len(calls),7)
