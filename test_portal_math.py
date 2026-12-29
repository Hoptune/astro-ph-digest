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
            # Simulate the private session API; never contact the real backend in CI.
            session={"connected":False}
            def mock_session(route):
                assert route.request.method=="GET"
                route.fulfill(status=200 if session["connected"] else 401,
                              headers={"Access-Control-Allow-Origin":f"http://127.0.0.1:{server.server_port}",
                                       "Access-Control-Allow-Credentials":"true"},
                              json={"connected":True,"login":"Hoptune","votes":[],"follows":[]} if session["connected"] else {"error":"Sign in required"})
            page.route("https://auth.zwshao.com/session",mock_session)
            def mock_logout(route):
                if route.request.method=="OPTIONS":
                    route.fulfill(status=204,headers={"Access-Control-Allow-Origin":f"http://127.0.0.1:{server.server_port}","Access-Control-Allow-Credentials":"true","Access-Control-Allow-Methods":"POST, OPTIONS","Access-Control-Allow-Headers":"Content-Type"})
                    return
                assert route.request.method=="POST"
                session["connected"]=False
                route.fulfill(status=200,headers={"Access-Control-Allow-Origin":f"http://127.0.0.1:{server.server_port}","Access-Control-Allow-Credentials":"true"},json={"ok":True})
            page.route("https://auth.zwshao.com/logout",mock_logout)
            dispatches=[]
            def mock_deepseek(route):
                headers={"Access-Control-Allow-Origin":f"http://127.0.0.1:{server.server_port}","Access-Control-Allow-Credentials":"true","Access-Control-Allow-Methods":"GET, POST, OPTIONS","Access-Control-Allow-Headers":"Content-Type"}
                if route.request.method=="OPTIONS":
                    route.fulfill(status=204,headers=headers)
                elif route.request.method=="POST":
                    dispatches.append(route.request.post_data_json)
                    route.fulfill(status=202,headers=headers,json={"accepted":True,"id":456})
                else:
                    route.fulfill(status=200,headers=headers,json={"runs":[{"id":456,"title":"DeepSeek test","status":"in_progress"}] if dispatches else []})
            page.route("https://auth.zwshao.com/deepseek/**",mock_deepseek)
            # Fixture is mock-only, never published as a real report.
            archive_url="https://raw.githubusercontent.com/Hoptune/astro-ph-digest/deepseek-reports/deepseek/"
            sample={"date":"2026-11-25","provider":"deepseek","model":"deepseek-flash","run_id":12345,"coverage":{"scope":"standard"},"summary":"Mock alternative report","highlights":[],"papers":[]}
            page.route(archive_url+"index.json",lambda route:route.fulfill(json={"version":1,"reports":[{"date":"2026-11-25","model":"deepseek-flash","run_id":12345,"scope":"standard","paper_count":0},{"date":"2026-11-25","model":"deepseek-flash","run_id":12344,"scope":"standard","paper_count":0}]}))
            page.route(archive_url+"2026-11-25/deepseek-flash/12345.json",lambda route:route.fulfill(json=sample))
            # Keep the historical math fixture independent of current announcements.
            page.route("**/daily/index.json",lambda route:route.fulfill(json={"dates":[]}))
            page.route("**/reports/antigravity/index.json",lambda route:route.fulfill(json={"dates":[]}))
            page.route("**/reports/index.json",lambda route:route.fulfill(json={"dates":["2026-11-26"]}))
            import json
            report=json.loads((Path(__file__).resolve().parent/"reports/2026-11-26.json").read_text())
            page.goto(f"http://127.0.0.1:{server.server_port}/",wait_until="load",timeout=60000)
            expect(page.locator("#report-controls")).to_be_visible()
            expect(page.locator("#liked")).not_to_be_visible()
            expect(page.locator("#provider")).to_have_value("gpt")
            page.locator("#date").select_option("2026-11-25")
            expect(page.locator("#provider")).to_have_value("deepseek:12345")
            expect(page.locator("#provider option")).to_have_count(1)
            expect(page.locator("#summary .summary-text")).to_contain_text("Mock alternative report")
            expect(page.locator("#summary")).to_contain_text("DeepSeek Flash")
            page.locator("#date").select_option("2026-11-26")
            expect(page.locator("#provider")).to_have_value("gpt")
            expect(page.locator("#summary .summary-text")).to_contain_text(report["summary"])
            expect(page.locator("#date option[value='2026-11-26']")).to_have_count(1,timeout=30000)
            expect(page.locator("#date option[value^=preview]")).to_have_count(0)
            expect(page.locator("#date")).not_to_contain_text("Historical test")
            page.locator("#date").select_option("2026-11-26")
            page.locator("#search").fill("Small-scale priors for large-scale cosmology")
            card=page.locator("#papers article")
            expect(card).to_have_count(1,timeout=30000)
            expect(card.locator("h3 .katex")).to_have_count(1)
            expect(card.locator(".paper-story .katex").first).to_be_visible()
            expect(page.locator("#summary .highlight-link")).to_have_count(len(report["highlights"]))
            expect(page.locator("#summary .summary-highlights li")).to_have_count(len(report["highlights"]))
            expect(page.locator("#summary .summary-text")).to_contain_text(report["summary"])
            expect(page.locator("#summary .method")).to_have_count(0)
            expect(page.locator("#summary")).not_to_contain_text("Provisional editorial")
            details=card.locator("details.paper-abstract")
            expect(card.first.locator(".paper-links + details.paper-abstract + .paper-story")).to_have_count(1)
            expect(card.first.locator("details.paper-abstract")).not_to_have_attribute("open", "")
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
            expect(page.locator("#papers article")).to_have_count(len(report["papers"]))
            # All areas must use one globally sorted list, not category blocks.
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
            # Every highlight resolves to a paper in this report, even when filters hide it.
            expected_links=["#paper-"+h["paper_ids"][0] for h in report["highlights"]]
            assert page.locator("#summary .highlight-link").evaluate_all("(nodes) => nodes.map(n => n.getAttribute('href'))")==expected_links
            expect(page.get_by_role("heading",name="Recommended reading")).to_have_count(0)
            for href in expected_links:
                page.locator("#search").fill("no-paper-matches-this-unique-query")
                expect(page.locator("#papers article")).to_have_count(0)
                page.locator("#summary a[href='"+href+"']").click()
                expect(page.locator('[id="'+href[1:]+'"]')).to_be_in_viewport()
                assert page.evaluate("location.hash")==href
                expect(page.locator("#search")).to_have_value("")
            assert actual_ids()==expected_ids(ordered)
            print("All highlight links resolve to the correct paper summaries")
            print("Global relevance and category ranking verified for",len(ordered),"papers")
            print("Rendered math nodes:",page.locator("#papers .katex").count())
            print("Fallback math errors:",page.locator("#papers .katex-error").count())
            # Account status must reflect an authenticated session, not a URL flag.
            expect(page.locator("#account-button")).to_have_text("Sign in with GitHub")
            expect(page.locator(".owner-actions")).to_have_count(0)
            expect(page.locator("#generation-toggle")).not_to_be_visible()
            session["connected"]=True
            page.reload(wait_until="load")
            expect(page.locator("#account-button")).to_have_text("✓ Signed in as Hoptune",timeout=20000)
            expect(page.locator("#liked")).to_be_visible()
            expect(page.locator("#papers article").first.get_by_role("button",name="Like",exact=True)).to_be_visible()
            expect(page.locator("#generation-toggle")).to_be_visible()
            expect(page.locator("#generation-panel")).not_to_be_visible()
            expect(page.locator(".digest-heading .account-controls #generation-toggle")).to_be_visible()
            page.locator("#generation-toggle").click()
            expect(page.get_by_role("dialog",name="Generate digest")).to_be_visible()
            assert page.locator("#generation-panel").evaluate("(d)=>d.matches(':modal')")
            page.keyboard.press("Escape")
            expect(page.locator("#generation-panel")).not_to_be_visible()
            expect(page.locator("#generation-toggle")).to_be_focused()
            page.locator("#generation-toggle").click()
            page.locator("#generation-close").click()
            expect(page.locator("#generation-panel")).not_to_be_visible()
            page.locator("#generation-toggle").click()
            expect(page.locator("#generation-date")).to_have_value("2026-11-26")
            expect(page.locator("#deepseek-scope")).to_have_count(0)
            expect(page.locator("#generation-model option")).to_have_count(2)
            expect(page.locator("#generation-model option[value=gpt]")).to_have_count(0)
            expect(page.locator("#provider option[value=gpt]")).to_have_count(1)
            page.locator("#generation-model").select_option("deepseek-v4-pro")
            page.locator("#generation-submit").click()
            expect(page.locator("#deepseek-status")).to_contain_text("Request accepted")
            expect(page.locator("#deepseek-runs")).to_contain_text("Running")
            assert dispatches==[{"date":"2026-11-26","model":"deepseek-v4-pro"}]
            expect(page.locator("#generation-submit")).to_be_disabled()
            page.locator("#generation-close").click()
            expect(page.locator("#generation-panel")).not_to_be_visible()
            page.locator("#generation-toggle").click()
            expect(page.locator("#deepseek-runs")).to_contain_text("Running")
            page.locator("#generation-close").click()
            assert len(dispatches)==1
            # Verify optimistic in-place feedback: zero DOM rebuild, follow drawer stays open, and error rolls back.
            feedback_calls=[]
            fail_next_feedback=[False]
            def mock_feedback(route):
                headers={"Access-Control-Allow-Origin":f"http://127.0.0.1:{server.server_port}","Access-Control-Allow-Credentials":"true","Access-Control-Allow-Methods":"POST, OPTIONS","Access-Control-Allow-Headers":"Content-Type"}
                if route.request.method=="OPTIONS":
                    route.fulfill(status=204,headers=headers)
                    return
                body=route.request.post_data_json
                feedback_calls.append(body)
                if fail_next_feedback[0]:
                    fail_next_feedback[0]=False
                    route.fulfill(status=502,headers=headers,json={"error":"Simulated failure"})
                else:
                    route.fulfill(status=200,headers=headers,json={"ok":True})
            page.route("https://auth.zwshao.com/feedback",mock_feedback)
            first_card=page.locator("#papers article").first
            page.evaluate("() => { document.querySelector('#papers article').dataset.sameNode = 'yes'; }")
            follow_drawer=first_card.locator("details.follow")
            follow_drawer.locator("summary").click()
            expect(follow_drawer).to_have_attribute("open","")
            like_btn=first_card.get_by_role("button",name="Like",exact=True)
            like_btn.click()
            expect(like_btn).to_have_attribute("aria-pressed","true")
            # Card node was NOT destroyed/rebuilt and follow drawer stayed open!
            assert first_card.get_attribute("data-same-node")=="yes"
            expect(follow_drawer).to_have_attribute("open","")
            author_btn=follow_drawer.locator("button.author").first
            author_btn.click()
            expect(author_btn).to_have_attribute("aria-pressed","true")
            expect(follow_drawer).to_have_attribute("open","")
            expect(page.locator("#status")).to_have_text("Feedback saved privately.",timeout=10000)
            assert len(feedback_calls)==2
            # Error rollback reverts button without rebuilding DOM.
            fail_next_feedback[0]=True
            like_btn.click()
            expect(page.locator("#status")).to_contain_text("Feedback not saved",timeout=10000)
            expect(like_btn).to_have_attribute("aria-pressed","true")
            assert first_card.get_attribute("data-same-node")=="yes"
            print("Optimistic in-place feedback, drawer persistence and rollback verified")
            page.locator("#account-button").click()
            expect(page.locator(".owner-panel")).to_have_count(0)
            expect(page.locator("#token")).to_have_count(0)
            expect(page.locator("#disconnect")).to_be_visible()
            page.locator("#disconnect").click()
            expect(page.locator("#account-button")).to_have_text("Sign in with GitHub")
            expect(page.locator("#disconnect")).not_to_be_visible()
            expect(page.locator(".owner-actions")).to_have_count(0)
            expect(page.locator("#generation-toggle")).not_to_be_visible()
            expect(page.locator("#generation-panel")).not_to_be_visible()
            assert not session["connected"]
            page.reload(wait_until="load")
            expect(page.locator("#account-button")).to_have_text("Sign in with GitHub",timeout=20000)
            expect(page.locator(".owner-actions")).to_have_count(0)
            print("Account status, session restoration and signed-out controls verified with mock API")
            # Side-by-side Antigravity (Gemini) vs ChatGPT comparison on the same date.
            page.route("**/reports/antigravity/index.json",lambda route:route.fulfill(json={"dates":["2026-12-24"]}))
            page.route("**/reports/antigravity/2026-12-24.json",lambda route:route.fulfill(json={"date":"2026-12-24","provider":"antigravity","summary":"Antigravity Gemini comparison summary","highlights":[],"papers":[{"id":"2612.00002","title":"Antigravity paper","authors":["A. Author"],"abstract":"Test abstract","narrative":"Test brief","score":8.5,"section":"Cosmology & Galaxies"}]}))
            page.route("**/reports/index.json",lambda route:route.fulfill(json={"dates":["2026-12-24"]}))
            page.route("**/reports/2026-12-24.json",lambda route:route.fulfill(json={"date":"2026-12-24","provider":"gpt","summary":"ChatGPT comparison summary","highlights":[],"papers":[{"id":"2612.00003","title":"ChatGPT paper","authors":["B. Author"],"abstract":"Test abstract","narrative":"Test brief","score":7.9,"section":"Cosmology & Galaxies"}]}))
            page.reload(wait_until="load")
            expect(page.locator("#provider")).to_have_value("antigravity")
            expect(page.locator("#provider option[value=antigravity]")).to_have_text("Antigravity (Gemini)")
            expect(page.locator("#provider option[value=gpt]")).to_have_text("ChatGPT")
            expect(page.locator("#summary")).to_contain_text("Antigravity Gemini comparison summary")
            page.locator("#provider").select_option("gpt")
            expect(page.locator("#summary")).to_contain_text("ChatGPT comparison summary")
            # Empty indexes: public readers see no disabled filters; owners can still generate.
            page.route("**/reports/antigravity/index.json",lambda route:route.fulfill(json={"dates":[]}))
            page.route("**/reports/index.json",lambda route:route.fulfill(json={"dates":[]}))
            page.route(archive_url+"index.json",lambda route:route.fulfill(json={"version":1,"reports":[]}))
            page.reload(wait_until="load")
            expect(page.get_by_role("heading",name="No digests available yet.")).to_be_visible()
            expect(page.locator("#report-controls")).not_to_be_visible()
            expect(page.locator("#liked")).not_to_be_visible()
            expect(page.locator("#generation-toggle")).not_to_be_visible()
            session["connected"]=True
            page.reload(wait_until="load")
            expect(page.locator("#generation-toggle")).to_be_visible()
            expect(page.locator("#report-controls")).not_to_be_visible()
            page.locator("#generation-toggle").click()
            expect(page.get_by_role("dialog",name="Generate digest")).to_be_visible()
            page.locator("#generation-close").click()
            # Check automatic feed precedence and links with a newer listing.
            page.route("**/daily/index.json",lambda route:route.fulfill(json={"dates":["2026-12-17"]}))
            page.route("**/daily/2026-12-17.json",lambda route:route.fulfill(json={"date":"2026-12-17","provider":"arxiv","papers":[{"id":"2612.00001","title":"Automatic listing","authors":["Test Author"],"abstract":"Example"}]}))
            page.reload(wait_until="load")
            expect(page.locator("#provider")).to_have_value("daily")
            expect(page.locator("#date")).to_have_value("2026-12-17")
            expect(page.locator("article h3 a")).to_have_attribute("href","https://arxiv.org/abs/2612.00001")
            browser.close()
    finally:
        server.shutdown()

if __name__=="__main__":
    main()
