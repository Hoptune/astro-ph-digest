import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {DatabaseSync} from 'node:sqlite';
import {handle,normalizeEvent,foldFeedback} from './worker.mjs';

const origin='https://auth.zwshao.com', portal='https://zwshao.com';
function setup({legacySchema=false}={}){
  const sql=new DatabaseSync(':memory:');
  let schema=readFileSync(new URL('./schema.sql',import.meta.url),'utf8');
  if(legacySchema)schema=schema.split('CREATE TABLE IF NOT EXISTS feedback_meta')[0];
  sql.exec(schema);
  const db={prepare(query){const statement=sql.prepare(query);const wrap=(...args)=>({first:async()=>statement.get(...args),run:async()=>statement.run(...args),all:async()=>({results:statement.all(...args)})});return {bind:(...args)=>wrap(...args),...wrap()}},batch:async jobs=>Promise.all(jobs.map(j=>j.run()))};
  const env={DB:db,AUTH_ORIGIN:origin,PORTAL_ORIGIN:portal,PORTAL_URL:portal+'/astro-ph-digest/',OWNER:'Hoptune',OWNER_ID:'37148006',FEEDBACK_REPO:'Hoptune/astro-ph-feedback',FEEDBACK_ISSUE:'1',GITHUB_CLIENT_ID:'test-client',GITHUB_CLIENT_SECRET:'test-secret',SESSION_ENCRYPTION_KEY:Buffer.alloc(32,17).toString('base64url')};
  return {env,sql};
}
function req(path,method='GET',cookie='',body,site=portal){return new Request(origin+path,{method,headers:{...(site?{Origin:site}:{}),...(cookie?{Cookie:cookie}:{}),...(body!==undefined?{'Content-Type':'application/json'}:{})},...(body!==undefined?{body:JSON.stringify(body)}:{})})}
function cookies(r,name){return r.headers.getSetCookie().find(s=>s.startsWith(name+'='))?.split(';')[0]||''}
function stub(t,{owner='Hoptune',privateRepo=true,activeRun=false,actionsDenied=false,installationAccess='write',digestInstalled=true}={}){
  let exchanges=0,posts=[],comments=[],dispatches=[];
  t.mock.method(globalThis,'fetch',async(url,opts)=>{
    assert.equal(opts.redirect,"manual","Use Cloudflare-compatible redirect mode without forwarding credentials");
    const u=new URL(url);
    const reply=data=>new Response(JSON.stringify(data),{headers:{'Content-Type':'application/json'}});
    if(u.origin==='https://github.com'&&u.pathname==='/login/oauth/access_token'){
      exchanges++;
      assert.equal(opts.body.get('client_secret'),'test-secret');
      assert.ok(opts.body.get('code_verifier')||opts.body.get('refresh_token'));
      return reply({access_token:'test-access-'+exchanges,refresh_token:'test-refresh-'+exchanges,expires_in:3600});
    }
    if(u.origin==='https://raw.githubusercontent.com'){
      assert.equal(opts.headers.Authorization,undefined);
      if(u.pathname!=='/Hoptune/astro-ph-digest/arxiv-ingest/ingest/2026-11-26/manifest.json')return new Response(null,{status:404});
      return reply({date:'2026-11-26',source_policy:'official arXiv only',complete_astro_ph:true,paper_count:254,files:['chunk']});
    }
    assert.equal(u.origin,'https://api.github.com');
    if(u.pathname==='/user/installations')return reply({installations:[{id:100,account:{id:37148006},permissions:{actions:installationAccess}}]});
    if(u.pathname==='/user/installations/100/repositories')return reply({repositories:digestInstalled?[{full_name:'Hoptune/astro-ph-digest'}]:[{full_name:'Hoptune/astro-ph-feedback'}]});
    if(u.pathname==='/repos/Hoptune/astro-ph-digest/actions/workflows/deepseek-alternative.yml/runs'){
      if(actionsDenied)return new Response(null,{status:403});
      return reply({workflow_runs:activeRun?[{id:123,actor:{id:37148006},event:'workflow_dispatch',head_branch:'main',status:'in_progress',display_title:'DeepSeek test'}]:[]});
    }
    if(u.pathname==='/repos/Hoptune/astro-ph-digest/actions/workflows/deepseek-alternative.yml/dispatches'){
      dispatches.push(JSON.parse(opts.body));return reply({workflow_run_id:456});
    }
    assert.match(opts.headers.Authorization,/^Bearer test-access-/);
    if(u.pathname==='/user')return reply({login:owner,id:37148006});
    if(u.pathname==='/repos/Hoptune/astro-ph-feedback')return reply({private:privateRepo,full_name:'Hoptune/astro-ph-feedback'});
    if(u.pathname.endsWith('/issues/1/comments')){
      if(opts.method==='POST'){const c={user:{login:owner},body:JSON.parse(opts.body).body};posts.push(c);comments.push(c);return reply(c)}
      return reply(comments);
    }
    assert.fail('Unexpected request '+u.pathname);
  });
  return {posts,dispatches,get exchanges(){return exchanges}};
}
async function login(env){
  const start=await handle(req('/login','GET','',undefined,null),env);
  assert.equal(start.status,303);
  const stateCookie=cookies(start,'__Host-astro_state'),url=new URL(start.headers.get('Location'));
  assert.equal(url.origin,'https://github.com');
  assert.equal(url.searchParams.get('code_challenge_method'),'S256');
  assert.ok(start.headers.getSetCookie()[0].includes('HttpOnly'));
  const cb='/callback?code=fake-code&state='+url.searchParams.get('state');
  const response=await handle(req(cb,'GET',stateCookie,undefined,null),env);
  return {response,stateCookie,cb,session:cookies(response,'__Host-astro_session')};
}
test('strict event normalization and owner-only latest-wins feedback',()=>{
  assert.equal(normalizeEvent({type:'astro-feedback-v1',arxiv_id:'2611.12345',vote:'1'}),null);
  assert.equal(normalizeEvent({type:'astro-feedback-v1',arxiv_id:'../../secret',vote:1}),null);
  assert.deepEqual(normalizeEvent({type:'astro-feedback-v1',arxiv_id:'2611.12345v2',vote:1,date:'ignored'}),{type:'astro-feedback-v1',arxiv_id:'2611.12345',vote:1});
  const c=(login,vote)=>({user:{login},body:JSON.stringify({type:'astro-feedback-v1',arxiv_id:'2611.12345',vote})});
  assert.deepEqual(foldFeedback([c('Hoptune',1),c('stranger',-1),c('Hoptune',0)],'Hoptune').votes,[['2611.12345',0]]);
});
test('owner login, encrypted session, replay rejection, private feedback and logout',async t=>{
  const fake=stub(t),{env,sql}=setup();
  const l=await login(env);
  assert.ok(l.session);
  assert.match(l.response.headers.get('Location'),/auth=connected/);
  const cookie=l.response.headers.getSetCookie().find(s=>s.startsWith('__Host-astro_session='));
  for(const flag of ['HttpOnly','Secure','SameSite=Lax','Max-Age=2592000'])assert.ok(cookie.includes(flag));
  const row=sql.prepare('SELECT * FROM sessions').get();
  assert.ok(!row.payload.includes('test-access')&&!row.payload.includes('test-refresh'));
  assert.notEqual(row.id,l.session.split('=')[1]);
  const replay=await handle(req(l.cb,'GET',l.stateCookie,undefined,null),env);
  assert.equal(replay.status,400);assert.match(await replay.text(),/Diagnostic: expired-state/);
  assert.equal(fake.exchanges,1);
  const s=await handle(req('/session','GET',l.session),env);
  assert.equal(s.status,200);assert.deepEqual(await s.json(),{connected:true,login:'Hoptune',votes:[],follows:[]});
  assert.equal(s.headers.get('Access-Control-Allow-Origin'),portal);
  const event={type:'astro-feedback-v1',arxiv_id:'2611.12345',vote:1};
  assert.equal((await handle(req('/feedback','POST',l.session,event,'https://attacker.example'),env)).status,403);
  assert.equal(fake.posts.length,0);
  assert.equal((await handle(req('/feedback','POST',l.session,event),env)).status,200);
  assert.equal(fake.posts.length,1);
  assert.deepEqual((await (await handle(req('/session','GET',l.session),env)).json()).votes,[['2611.12345',1]]);
  assert.equal((await handle(req('/logout','POST',l.session,{}),env)).status,200);
  assert.equal((await handle(req('/session','GET',l.session),env)).status,401);
  sql.close();
});
test('non-owner and public repo fail closed',async t=>{
  stub(t,{owner:'stranger'});
  const {env,sql}=setup(),l=await login(env);
  assert.equal(l.session,'');assert.equal(l.response.status,400);assert.match(await l.response.text(),/Diagnostic: owner-or-repo-check/);
  assert.equal(sql.prepare('SELECT count(*) AS n FROM sessions').get().n,0);sql.close();
});
test('private repository required',async t=>{
  stub(t,{privateRepo:false});const {env,sql}=setup(),l=await login(env);
  assert.equal(l.session,'');assert.equal(l.response.status,400);assert.match(await l.response.text(),/Diagnostic: owner-or-repo-check/);sql.close();
});
test('unauthenticated requests and untrusted origins cannot read feedback',async()=>{
  const {env,sql}=setup();
  assert.equal((await handle(req('/session'),env)).status,401);
  const r=await handle(req('/session','GET','',undefined,'https://attacker.example'),env);
  assert.equal(r.status,403);assert.equal(r.headers.get('Access-Control-Allow-Origin'),null);
  assert.equal((await handle(req('/feedback','POST','',{type:'astro-feedback-v1',arxiv_id:'2611.12345',vote:1}),env)).status,401);
  sql.close();
});

test('missing client secret has safe diagnostic and no session',async()=>{const {env,sql}=setup();delete env.GITHUB_CLIENT_SECRET;const l=await login(env);assert.equal(l.response.status,400);assert.match(await l.response.text(),/Diagnostic: missing-client-secret/);assert.equal(l.session,'');sql.close()});
test('incorrect GitHub credentials expose only fixed diagnostic',async t=>{const {env,sql}=setup();t.mock.method(globalThis,'fetch',async()=>new Response(JSON.stringify({error:'incorrect_client_credentials',error_description:'sensitive mock detail'})));const l=await login(env);const body=await l.response.text();assert.match(body,/Diagnostic: incorrect-client-credentials/);assert.ok(!body.includes('sensitive mock detail'));assert.equal(l.session,'');sql.close()});
test('session encryption configuration error has fixed diagnostic',async t=>{stub(t);const {env,sql}=setup();env.SESSION_ENCRYPTION_KEY='bad';const l=await login(env);assert.match(await l.response.text(),/Diagnostic: session-encryption/);assert.equal(l.session,'');sql.close()});

test('unexpected OAuth redirects are rejected without forwarding credentials',async t=>{const {env,sql}=setup();let calls=0;t.mock.method(globalThis,'fetch',async(url,opts)=>{calls++;assert.equal(opts.redirect,'manual');return new Response(null,{status:302,headers:{Location:'https://untrusted.example/'}})});const l=await login(env);assert.match(await l.response.text(),/Diagnostic: token-unexpected-redirect/);assert.equal(calls,1);assert.equal(l.session,'');sql.close()});
test('network failure gets distinct safe diagnostic',async t=>{const {env,sql}=setup();t.mock.method(globalThis,'fetch',async()=>{throw new Error('private error detail')});const l=await login(env);const body=await l.response.text();assert.match(body,/Diagnostic: token-network/);assert.ok(!body.includes('private error detail'));sql.close()});
test('non-JSON upstream HTTP error is safely identified',async t=>{const {env,sql}=setup();t.mock.method(globalThis,'fetch',async()=>new Response('private response',{status:403}));const l=await login(env);const body=await l.response.text();assert.match(body,/Diagnostic: token-non-json-403/);assert.ok(!body.includes('private response'));sql.close()});

test('owner-only DeepSeek dispatch validates date and model, blocks duplicate requests',async t=>{const fake=stub(t),{env,sql}=setup(),l=await login(env);const input={date:'2026-11-26',model:'deepseek-flash'};const call=(body=input,site=portal,session=l.session)=>handle(req('/deepseek/dispatch','POST',session,body,site),env);assert.equal((await call(input,'https://evil.example')).status,403);assert.equal((await call(input,portal,'')).status,401);assert.equal((await call({...input,model:'other'})).status,400);assert.equal((await call({...input,date:'2026-02-30'})).status,400);assert.equal((await call({...input,ref:'other'})).status,400);assert.equal((await call({...input,scope:'bad'})).status,400);const response=await call();assert.equal(response.status,202);assert.equal((await response.json()).id,456);assert.deepEqual(fake.dispatches,[{ref:'main',inputs:input}]);assert.equal((await call()).status,429);assert.equal(fake.dispatches.length,1);assert.equal((await handle(req('/deepseek/runs','GET',''),env)).status,401);assert.equal((await handle(req('/deepseek/runs','GET',l.session),env)).status,200);sql.close()});
test('DeepSeek overlapping runs are blocked',async t=>{const fake=stub(t,{activeRun:true}),{env,sql}=setup(),l=await login(env);assert.equal((await handle(req('/deepseek/dispatch','POST',l.session,{date:'2026-11-26',model:'deepseek-v4-pro'}),env)).status,409);assert.equal(fake.dispatches.length,0);sql.close()});
test('missing Actions permission fails closed',async t=>{const fake=stub(t,{actionsDenied:true}),{env,sql}=setup(),l=await login(env);assert.equal((await handle(req('/deepseek/runs','GET',l.session),env)).status,403);assert.equal((await handle(req('/deepseek/dispatch','POST',l.session,{date:'2026-11-26',model:'deepseek-flash'}),env)).status,403);assert.equal(fake.dispatches.length,0);sql.close()});

test('unarchived historical date can be dispatched for official recovery',async t=>{const fake=stub(t),{env,sql}=setup(),l=await login(env);const input={date:'2026-11-25',model:'deepseek-flash'};assert.equal((await handle(req('/deepseek/dispatch','POST',l.session,input),env)).status,202);assert.deepEqual(fake.dispatches,[{ref:'main',inputs:input}]);sql.close()});

test('Actions rejection distinguishes missing repository from insufficient permission',async t=>{for(const [settings,diagnosis] of [[{installationAccess:'read'},'actions-read-only'],[{digestInstalled:false},'digest-repository-not-installed'],[{},'actions-write-confirmed']]){const fake=stub(t,{actionsDenied:true,...settings}),{env,sql}=setup(),l=await login(env);const r=await handle(req('/deepseek/runs','GET',l.session),env);assert.equal(r.status,403);assert.match((await r.json()).error,new RegExp('run-list HTTP 403; diagnostic: '+diagnosis));assert.equal(fake.dispatches.length,0);sql.close();t.mock.restoreAll()}});

test('alternative screening scope is rejected',async t=>{const fake=stub(t),{env,sql}=setup(),l=await login(env);const input={date:'2026-11-26',model:'deepseek-flash',scope:'extended'};assert.equal((await handle(req('/deepseek/dispatch','POST',l.session,input),env)).status,400);assert.equal(fake.dispatches.length,0);sql.close()});

test('retired GPT request routes cannot create requests',async t=>{const fake=stub(t),{env,sql}=setup(),l=await login(env);assert.equal((await handle(req('/chatgpt/request','GET',l.session),env)).status,404);assert.equal((await handle(req('/chatgpt/request','POST',l.session,{date:'2026-11-26'}),env)).status,404);assert.equal(fake.dispatches.length,0);sql.close()});

test('D1-first feedback avoids per-click GitHub owner checks and mirrors asynchronously via waitUntil',async t=>{
  let ghCalls=[];
  const {env,sql}=setup();
  const baseFetch=stub(t);
  const origFetch=globalThis.fetch;
  globalThis.fetch=async(url,opts)=>{ghCalls.push(new URL(url).pathname);return origFetch(url,opts)};
  const l=await login(env);
  ghCalls=[];
  // First /session hydrates D1 once from GitHub issue comments (no /user or /repos call).
  const s1=await handle(req('/session','GET',l.session),env);
  assert.equal(s1.status,200);
  assert.deepEqual(ghCalls,['/repos/Hoptune/astro-ph-feedback/issues/1/comments']);
  // Second /session serves strictly from D1 with zero GitHub API calls!
  ghCalls=[];
  const s2=await handle(req('/session','GET',l.session),env);
  assert.equal(s2.status,200);
  assert.deepEqual(ghCalls,[]);
  // POST /feedback writes synchronously to D1 and mirrors via ctx.waitUntil.
  const bg=[];
  const ctx={waitUntil:p=>bg.push(p)};
  const p1=await handle(req('/feedback','POST',l.session,{type:'astro-follow-v1',author:'Jane Doe',follow:true}),env,ctx);
  assert.equal(p1.status,200);
  assert.equal(bg.length,1);
  // Already reflected in D1 immediately before waitUntil even settles!
  const s3=await (await handle(req('/session','GET',l.session),env)).json();
  assert.deepEqual(s3.follows,[['jane doe',true]]);
  await Promise.all(bg);
  assert.equal(baseFetch.posts.length,1);
  assert.ok(!ghCalls.includes('/user')&&!ghCalls.includes('/repos/Hoptune/astro-ph-feedback'));
  sql.close();
});

test('gracefully falls back to GitHub issue when D1 feedback tables are not migrated yet',async t=>{
  const fake=stub(t),{env,sql}=setup({legacySchema:true}),l=await login(env);
  const bg=[];
  const ctx={waitUntil:p=>bg.push(p)};
  assert.equal((await handle(req('/session','GET',l.session),env)).status,200);
  assert.equal((await handle(req('/feedback','POST',l.session,{type:'astro-feedback-v1',arxiv_id:'2612.00001',vote:1}),env,ctx)).status,200);
  assert.equal(bg.length,0);
  assert.equal(fake.posts.length,1);
  assert.deepEqual((await (await handle(req('/session','GET',l.session),env)).json()).votes,[['2612.00001',1]]);
  sql.close();
});
