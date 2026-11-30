import unittest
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
