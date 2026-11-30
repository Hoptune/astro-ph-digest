"""Browser smoke test: render original math and retain it after UI updates."""
import functools
import http.server
import threading
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

def main():
    handler=functools.partial(http.server.SimpleHTTPRequestHandler,directory=str(Path(__file__).resolve().parent))
    server=http.server.ThreadingHTTPServer(("127.0.0.1",0),handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch()
            page=browser.new_page(viewport={"width":390,"height":844})
            page.goto(f"http://127.0.0.1:{server.server_port}/",wait_until="load",timeout=60000)
            expect(page.locator("#date option[value='2026-11-26']")).to_have_count(1,timeout=30000)
            page.locator("#date").select_option("2026-11-26")
            page.locator("#search").fill("Small-scale priors for large-scale cosmology")
            card=page.locator("#papers article")
            expect(card).to_have_count(1,timeout=30000)
            expect(card.locator("h3 .katex")).to_have_count(1)
            expect(card.locator(".paper-story .katex").first).to_be_visible()
            expect(page.locator("#summary .katex").first).to_be_visible()
            details=card.locator("details.paper-abstract")
            expect(details).not_to_have_attribute("open","")
            details.locator("summary").click()
            expect(details.locator(".katex").first).to_be_visible()
            page.locator("#search").fill("no-paper-matches-this-unique-query")
            expect(page.locator("#papers article")).to_have_count(0)
            page.locator("#search").fill("Small-scale priors for large-scale cosmology")
            expect(card.locator("h3 .katex")).to_have_count(1)
            expect(card.locator("details.paper-abstract .katex").first).to_be_visible()
            # Verify all currently supported delimiters and blocked trusted commands
            # on a synthetic, local DOM element, independent of report content.
            result=page.evaluate(r"""() => {
                const probe=document.createElement('div');
                probe.textContent=String.raw`$x_i$ \(\alpha\) $$y^2$$ \[\frac{1}{2}\] $\AAng$`;
                renderPaperMath(probe);
                return {count:probe.querySelectorAll('.katex').length,display:probe.querySelectorAll('.katex-display').length,errors:probe.querySelectorAll('.katex-error').length};
            }""")
            assert result == {"count":5,"display":2,"errors":0},result
            page.locator("#search").fill("")
            expect(page.locator("#papers article")).to_have_count(63)
            # All areas must use one globally sorted list, not category blocks.
            import json
            report=json.loads((Path(__file__).resolve().parent/"reports/2026-11-26.json").read_text())
            ordered=sorted(report["papers"],key=lambda p:-(p.get("score") or 0))
            def expected_ids(papers):
                import re
                return ["paper-"+re.sub(r"v\d+$","",str(p["id"])) for p in papers]
            def actual_ids():
                return page.locator("#papers article").evaluate_all("(nodes) => nodes.map(n => n.id)")
            expect(page.locator("#papers .group")).to_have_count(1)
            assert actual_ids()==expected_ids(ordered), "All areas is not globally relevance-ranked"
            for section in ("Cosmology & Galaxies","Stellar Evolution & Chemical Abundances","Other noteworthy papers"):
                page.get_by_role("button",name=section).click()
                selected=[p for p in ordered if p["section"]==section]
                expect(page.locator("#papers article")).to_have_count(len(selected))
                assert actual_ids()==expected_ids(selected), "Incorrect category ranking: "+section
            page.get_by_role("button",name="All areas").click()
            assert actual_ids()==expected_ids(ordered), "Global ranking not restored"
            print("Global relevance and category ranking verified for",len(ordered),"papers")
            print("Rendered math nodes:",page.locator("#papers .katex").count())
            print("Fallback math errors:",page.locator("#papers .katex-error").count())
            browser.close()
    finally:
        server.shutdown()

if __name__=="__main__":
    main()
