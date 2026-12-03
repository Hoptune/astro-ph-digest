import unittest
import tempfile
import json
import os
from pathlib import Path
from unittest.mock import patch
import collect_arxiv
from collect_arxiv import parse_listing, NOW

def row(pid, abstract=True):
    return f'''<dt><a href="/abs/{pid}">arXiv:{pid}</a></dt>
    <dd><div class="list-title">Title: Example {pid}</div>
    <div class="list-authors"><a>Example Author</a></div>
    <div class="list-subjects">Subjects: Cosmology (astro-ph.CO)</div>
    {'<p class="mathjax">An official abstract.</p>' if abstract else ''}
    </dd>'''

def page(body):
    return ("<html><body><h3>Showing new listings for "+NOW.strftime("%A, %d %B %Y")+"</h3>"+body+"</body></html>").encode()

def parse(body, parser="html.parser"):
    return parse_listing("astro-ph","https://arxiv.org/list/astro-ph/new",page(body),None,parser)[1]

class ListingRegressionTests(unittest.TestCase):
    def test_split_sections_and_heading_levels(self):
        body=('<h3>New submissions (showing 2 of 2 entries)</h3><dl>'+row("2611.00001")+'</dl>'
              '<h4>Cosmology</h4><dl>'+row("2611.00002")+'</dl>'
              '<h2>Cross-lists (showing 1 of 1 entries)</h2><dl>'+row("2611.00003")+'</dl>'
              '<h3>Replacements (showing 1 of 1 entries)</h3><dl>'+row("2611.00004v2",False)+'</dl>')
        for parser in ("html.parser","lxml","html5lib"):
            with self.subTest(parser=parser):
                rows=parse(body,parser)
                self.assertEqual([p["kind"] for p in rows],["new","new","cross-list","replacement"])
                self.assertEqual(rows[-1]["abstract"],"")
    def test_original_comments(self):
        entry=row("2611.00001").replace("</dd>",'<div class="list-comments">Comments: 12 pages, accepted by A&amp;A</div></dd>')
        rows=parse('<h3>New submissions (showing 2 of 2 entries)</h3><dl>'+entry+row("2611.00002")+'</dl>')
        self.assertEqual(rows[0]["arxiv_comments"],"12 pages, accepted by A&A")
        self.assertEqual(rows[1]["arxiv_comments"],"")
    def test_official_page_comments(self):
        raw=b'<meta name="citation_title" content="Title"><meta name="citation_author" content="Author"><blockquote class="abstract">Abstract: Test</blockquote><td class="tablecell comments">Submitted to ApJ</td>'
        collect_arxiv.official_abstract.cache_clear()
        try:
            with patch.object(collect_arxiv,"request",return_value=(raw,None)), patch.object(collect_arxiv.time,"sleep"):
                self.assertEqual(collect_arxiv.official_abstract("2611.00001")["arxiv_comments"],"Submitted to ApJ")
        finally:
            collect_arxiv.official_abstract.cache_clear()
    def test_incomplete_count_fails(self):
        with self.assertRaises(ValueError):
            parse('<h3>New submissions (showing 2 of 2 entries)</h3><dl>'+row("2611.00001")+'</dl>')
    def test_truncated_listing_fails(self):
        with self.assertRaises(ValueError):
            parse('<h3>New submissions (showing 1 of 2 entries)</h3><dl>'+row("2611.00001")+'</dl>')
    def test_duplicate_ids_fail(self):
        with self.assertRaises(ValueError):
            parse('<h3>New submissions (showing 2 of 2 entries)</h3><dl>'+row("2611.00001")+row("2611.00001")+'</dl>')
    def test_alternate_official_headings(self):
        rows=parse('<h3>New submissions (showing 1 of 1 entries)</h3><dl>'+row("2611.00001")+'</dl><h3>Cross submissions (showing 1 of 1 entries)</h3><dl>'+row("2611.00002")+'</dl><h3>Replacement submissions (showing 1 of 1 entries)</h3><dl>'+row("2611.00003v2")+'</dl>')
        self.assertEqual([r["kind"] for r in rows],["new","cross-list","replacement"])
    def test_zero_section(self):
        rows=parse('<h3>New submissions (showing 0 of 0 entries)</h3><h3>Cross-lists (showing 1 of 1 entries)</h3><dl>'+row("2611.00001")+'</dl>')
        self.assertEqual(rows[0]["kind"],"cross-list")

    def test_same_announcement_polls_aggregate_only_and_does_not_rewrite_pointer(self):
        calls=[]
        def fetch(cat):
            calls.append(cat)
            p={"id":"2611.00001","title":"Example","authors":["A. Author"],"abstract":"An abstract.","subjects":"astro-ph.CO","kind":"new","listing":cat,"source":"https://arxiv.org/abs/2611.00001"}
            return NOW.date().isoformat(),[p],{"category":cat,"count":1}
        with tempfile.TemporaryDirectory() as tmp:
            previous=Path(tmp)/"previous.json"
            previous.write_text(json.dumps({"date":NOW.date().isoformat(),"source_policy":"official arXiv only","complete_astro_ph":True}))
            output=Path(tmp)/"output.txt"
            with patch.object(collect_arxiv,"ROOT",Path(tmp)/"ingest"), patch.object(collect_arxiv,"fetch",side_effect=fetch), patch.object(collect_arxiv.time,"sleep"), patch.dict(os.environ,{"ARXIV_PREVIOUS_MANIFEST":str(previous),"GITHUB_OUTPUT":str(output)}):
                result=collect_arxiv.main()
            self.assertFalse(result)
            self.assertEqual(calls,["astro-ph"])
            self.assertFalse((Path(tmp)/"ingest"/"latest.json").exists())
            self.assertEqual(output.read_text(), "updated=false\n")

    def test_collection_only_requests_astro_ph(self):
        calls=[]
        def fetch(cat):
            calls.append(cat)
            p={"id":"2611.00001","title":"Example","authors":["A. Author"],"abstract":"An abstract.","subjects":"astro-ph.CO","kind":"new","listing":cat,"source":"https://arxiv.org/abs/2611.00001"}
            return NOW.date().isoformat(),[p],{"category":cat,"count":1}
        with tempfile.TemporaryDirectory() as tmp:
            previous=Path(tmp)/"previous.json"
            previous.write_text(json.dumps({"date":"2000-01-01","source_policy":"official arXiv only","complete_astro_ph":True}))
            output=Path(tmp)/"output.txt"
            with patch.object(collect_arxiv,"ROOT",Path(tmp)/"ingest"), patch.object(collect_arxiv,"fetch",side_effect=fetch), patch.object(collect_arxiv.time,"sleep"), patch.dict(os.environ,{"ARXIV_PREVIOUS_MANIFEST":str(previous),"GITHUB_OUTPUT":str(output)}):
                result=collect_arxiv.main()
            self.assertTrue(result)
            self.assertEqual(output.read_text(),"updated=true\n")
            manifest=json.loads((Path(tmp)/"ingest"/"latest.json").read_text())
            self.assertEqual(manifest["paper_count"],1)
            self.assertEqual(manifest["collection_scope"],"astro-ph-only")
        self.assertEqual(calls,list(collect_arxiv.CATEGORIES))
        self.assertEqual(len(calls),7)

if __name__=="__main__":
    unittest.main()
