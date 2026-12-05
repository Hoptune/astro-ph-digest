import test from "node:test";
import assert from "node:assert/strict";
import {parseAnnouncementDate,shouldDispatch,checkAndDispatch} from "./worker.mjs";

test("parses official arXiv announcement date",()=>{
  assert.equal(parseAnnouncementDate("<h3>Showing new listings for Friday, 4 December 2026</h3>"),"2026-12-04");
});
test("rejects listing without official announcement date",()=>{
  assert.throws(()=>parseAnnouncementDate("<html>temporarily unavailable</html>"),/no recognizable announcement date/);
});
test("dispatches only for a strictly newer announcement",()=>{
  assert.equal(shouldDispatch("2026-12-05","2026-12-04"),true);
  assert.equal(shouldDispatch("2026-12-04","2026-12-04"),false);
  assert.equal(shouldDispatch("2026-12-03","2026-12-04"),false);
});

test("does not dispatch when official announcement already matches pointer",async()=>{
  const fakeFetch=async(url)=>{
    if(String(url).startsWith("https://arxiv.org/list/astro-ph/new"))
      return new Response("<h3>Showing new listings for Friday, 4 December 2026</h3>",{status:200});
    if(String(url).startsWith("https://raw.githubusercontent.com/Hoptune/astro-ph-digest/arxiv-ingest/ingest/latest.json"))
      return new Response(JSON.stringify({date:"2026-12-04",source_policy:"official arXiv only",complete_astro_ph:true}),{status:200});
    throw new Error("Unexpected URL "+url);
  };
  assert.deepEqual(await checkAndDispatch({},fakeFetch,new Date("2026-12-05T00:00:00Z")),
    {status:"current",announced:"2026-12-04",latest:"2026-12-04"});
});
