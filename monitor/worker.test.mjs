import test from "node:test";
import assert from "node:assert/strict";
import {parseAnnouncementDate,shouldDispatch} from "./worker.mjs";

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
