// GitHub App user OAuth; tokens never leave the Worker and encrypted D1 storage.
const DAY=86400, SESSION_AGE=30*DAY, STATE_AGE=600;
const SESSION="__Host-astro_session", STATE="__Host-astro_state";
const enc=new TextEncoder(), dec=new TextDecoder();
class HttpError extends Error { constructor(status,message){super(message);this.status=status} }
const now=()=>Math.floor(Date.now()/1000);
const b64=bytes=>btoa(String.fromCharCode(...bytes)).replace(/\+/g,"-").replace(/\//g,"_").replace(/=+$/,"");
const unb64=s=>Uint8Array.from(atob(s.replace(/-/g,"+").replace(/_/g,"/").padEnd(Math.ceil(s.length/4)*4,"=")),c=>c.charCodeAt(0));
const random=()=>b64(crypto.getRandomValues(new Uint8Array(32)));
const hash=async s=>b64(new Uint8Array(await crypto.subtle.digest("SHA-256",enc.encode(s))));
const key=s=>s.normalize("NFKC").trim().toLowerCase().replace(/\s+/g," ");
const pid=s=>s.replace(/v\d+$/,"");
const validId=s=>typeof s==="string"&&/^(?:\d{4}\.\d{4,5}|[a-z][a-z0-9-]*(?:\.[A-Z]{2})?\/\d{7})(?:v\d+)?$/.test(s);
function cookie(req,name){return (req.headers.get("Cookie")||"").split(/;\s*/).find(x=>x.startsWith(name+"="))?.slice(name.length+1)||""}
function setCookie(name,value,age){return name+"="+value+"; Path=/; Secure; HttpOnly; SameSite=Lax; Max-Age="+Math.max(0,age)}
function headers(env,req){const h=new Headers({"Cache-Control":"no-store, private","Pragma":"no-cache","X-Content-Type-Options":"nosniff","Referrer-Policy":"no-referrer","Vary":"Origin"});if(req.headers.get("Origin")===env.PORTAL_ORIGIN){h.set("Access-Control-Allow-Origin",env.PORTAL_ORIGIN);h.set("Access-Control-Allow-Credentials","true")}return h}
function json(env,req,data,status=200,cookies=[]){const h=headers(env,req);h.set("Content-Type","application/json");for(const c of cookies)h.append("Set-Cookie",c);return new Response(JSON.stringify(data),{status,headers:h})}
function redirect(env,req,url,cookies=[]){const h=headers(env,req);h.set("Location",url);for(const c of cookies)h.append("Set-Cookie",c);return new Response(null,{status:303,headers:h})}
function portal(env,status){const u=new URL(env.PORTAL_URL);u.searchParams.set("auth",status);return u.href}
async function aes(env){const raw=unb64(env.SESSION_ENCRYPTION_KEY||"");if(raw.length!==32)throw new Error("Encryption key configuration");return crypto.subtle.importKey("raw",raw,"AES-GCM",false,["encrypt","decrypt"])}
async function seal(env,id,data){const iv=crypto.getRandomValues(new Uint8Array(12));const ciphertext=await crypto.subtle.encrypt({name:"AES-GCM",iv,additionalData:enc.encode(id)},await aes(env),enc.encode(JSON.stringify(data)));return b64(iv)+"."+b64(new Uint8Array(ciphertext))}
async function unseal(env,id,payload){const [iv,body]=payload.split(".");const data=await crypto.subtle.decrypt({name:"AES-GCM",iv:unb64(iv),additionalData:enc.encode(id)},await aes(env),unb64(body));return JSON.parse(dec.decode(data))}
async function github(token,path,opts={}){const response=await fetch("https://api.github.com"+path,{...opts,redirect:"manual",headers:{"Authorization":"Bearer "+token,"Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28","User-Agent":"astro-ph-digest-auth",...(opts.body?{"Content-Type":"application/json"}:{})}});if(!response.ok)throw new HttpError(response.status===401?401:502,"GitHub request failed");return response.json()}
class AuthFailure extends Error { constructor(reason){super(reason);this.reason=reason} }
async function exchange(env,params){
  if(!env.GITHUB_CLIENT_SECRET)throw new AuthFailure("missing-client-secret");
  // Cloudflare compatibility dates before fetch_redirect_error do not support
  // redirect:"error". Manual mode never forwards the secret to a redirect.
  let response;
  try{response=await fetch("https://github.com/login/oauth/access_token",{method:"POST",redirect:"manual",headers:{"Accept":"application/json","Content-Type":"application/x-www-form-urlencoded","User-Agent":"astro-ph-digest-auth"},body:new URLSearchParams({client_id:env.GITHUB_CLIENT_ID,client_secret:env.GITHUB_CLIENT_SECRET,...params})})}
  catch{throw new AuthFailure("token-network")}
  if(response.status>=300&&response.status<400)throw new AuthFailure("token-unexpected-redirect");
  let t;try{t=await response.json()}catch{throw new AuthFailure("token-non-json-"+response.status)}
  if(!t||typeof t!=="object")throw new AuthFailure("token-invalid-response");

  if(t.error==="incorrect_client_credentials")throw new AuthFailure("incorrect-client-credentials");
  if(t.error==="bad_verification_code")throw new AuthFailure("invalid-authorization-code");
  if(t.error==="redirect_uri_mismatch")throw new AuthFailure("redirect-uri-mismatch");
  if(!response.ok)throw new AuthFailure("token-http-"+response.status);
  if(!t.access_token)throw new HttpError(401,"GitHub authorization required");
  if(!t.refresh_token||!Number.isFinite(Number(t.expires_in))||Number(t.expires_in)<=0)throw new AuthFailure("expiring-tokens-required");
  return {access:t.access_token,refresh:t.refresh_token,accessExpires:now()+Number(t.expires_in)}
}
async function assertOwner(env,token){
  let u;try{u=await github(token,"/user")}catch(e){if(e.status===401)throw e;throw new AuthFailure("github-user-check")}
  if(key(u.login||"")!==key(env.OWNER)||String(u.id)!==String(env.OWNER_ID))throw new HttpError(403,"Owner only");
  let repo;try{repo=await github(token,"/repos/"+env.FEEDBACK_REPO)}catch(e){if(e.status===401)throw e;throw new AuthFailure("feedback-repo-access")}
  if(repo.private!==true||key(repo.full_name||"")!==key(env.FEEDBACK_REPO))throw new HttpError(403,"Private feedback repository required");return u.login
}
const issue=env=>"/repos/"+env.FEEDBACK_REPO+"/issues/"+env.FEEDBACK_ISSUE+"/comments";
export function normalizeEvent(x){if(!x||typeof x!=="object")return null;if(x.type==="astro-feedback-v1"&&validId(x.arxiv_id)&&Number.isInteger(x.vote)&&[-1,0,1].includes(x.vote))return {type:x.type,arxiv_id:pid(x.arxiv_id),vote:x.vote};if(x.type==="astro-follow-v1"&&typeof x.author==="string"&&x.author.trim().length>0&&x.author.length<=300&&typeof x.follow==="boolean")return {type:x.type,author:x.author.trim(),follow:x.follow};return null}
export function foldFeedback(comments,owner){const votes=new Map(),follows=new Map();for(const c of comments){if(key(c.user?.login||"")!==key(owner))continue;let x;try{x=normalizeEvent(JSON.parse(c.body))}catch{continue}if(!x)continue;if(x.type==="astro-feedback-v1")votes.set(x.arxiv_id,x.vote);else follows.set(key(x.author),x.follow)}return {votes:[...votes],follows:[...follows]}}
async function readFeedback(env,token){const comments=[];for(let page=1;page<=1000;page++){const rows=await github(token,issue(env)+"?per_page=100&page="+page);if(!Array.isArray(rows))throw new HttpError(502,"Invalid feedback response");comments.push(...rows);if(rows.length<100)return foldFeedback(comments,env.OWNER)}throw new HttpError(502,"Feedback log too large")}
async function cleanup(env){await env.DB.batch([env.DB.prepare("DELETE FROM sessions WHERE expires<=?").bind(now()),env.DB.prepare("DELETE FROM oauth_state WHERE expires<=?").bind(now())])}
async function start(env,req){await cleanup(env);const state=random(),verifier=random();await env.DB.prepare("INSERT INTO oauth_state (id,verifier,expires) VALUES (?,?,?)").bind(await hash(state),verifier,now()+STATE_AGE).run();const u=new URL("https://github.com/login/oauth/authorize");u.search=new URLSearchParams({client_id:env.GITHUB_CLIENT_ID,redirect_uri:env.AUTH_ORIGIN+"/callback",state,code_challenge:await hash(verifier),code_challenge_method:"S256"});return redirect(env,req,u.href,[setCookie(STATE,state,STATE_AGE)])}
// Only fixed diagnostic identifiers are exposed. Never return raw exception text,
// token responses, request URLs, cookies, codes or credentials.
async function callback(env,req,url){
  const state=url.searchParams.get("state")||"",code=url.searchParams.get("code")||"",stored=cookie(req,STATE),clear=setCookie(STATE,"",0);
  let stage="oauth-state";
  try{
    if(!state||state!==stored||!code||state.length>128||code.length>256)throw new AuthFailure("oauth-state");
    stage="state-storage";
    const row=await env.DB.prepare("DELETE FROM oauth_state WHERE id=? AND expires>? RETURNING verifier").bind(await hash(state),now()).first();
    if(!row)throw new AuthFailure("expired-state");
    stage="token-exchange";
    const tokens=await exchange(env,{code,redirect_uri:env.AUTH_ORIGIN+"/callback",code_verifier:row.verifier});
    stage="owner-or-repo-check";
    await assertOwner(env,tokens.access);
    const sid=random(),id=await hash(sid),expires=now()+SESSION_AGE;
    stage="session-encryption";
    const payload=await seal(env,id,tokens);
    stage="session-storage";
    const old=cookie(req,SESSION);if(old)await env.DB.prepare("DELETE FROM sessions WHERE id=?").bind(await hash(old)).run();
    await env.DB.prepare("INSERT INTO sessions (id,payload,expires) VALUES (?,?,?)").bind(id,payload,expires).run();
    return redirect(env,req,portal(env,"connected"),[clear,setCookie(SESSION,sid,SESSION_AGE)])
  }catch(e){
    const reason=e instanceof AuthFailure?e.reason:stage;
    const h=headers(env,req);h.set("Content-Type","text/plain; charset=utf-8");h.append("Set-Cookie",clear);
    return new Response("GitHub sign-in failed.\nDiagnostic: "+reason+"\nStart a new attempt at "+env.AUTH_ORIGIN+"/login.\nShare only the diagnostic identifier, not the address bar or credentials.",{status:400,headers:h})
  }
}
async function session(env,req){const sid=cookie(req,SESSION);if(!/^[A-Za-z0-9_-]{43}$/.test(sid))throw new HttpError(401,"Sign in required");const id=await hash(sid);let row=await env.DB.prepare("SELECT * FROM sessions WHERE id=? AND expires>?").bind(id,now()).first();if(!row)throw new HttpError(401,"Session expired");let t=await unseal(env,id,row.payload);if(t.accessExpires<=now()+60){const lock=now()+90;const got=await env.DB.prepare("UPDATE sessions SET refresh_lock=? WHERE id=? AND expires>? AND refresh_lock<=? AND payload=? RETURNING id").bind(lock,id,now(),now(),row.payload).first();if(!got)throw new HttpError(409,"Session refreshing; retry");try{t=await exchange(env,{grant_type:"refresh_token",refresh_token:t.refresh});await assertOwner(env,t.access);const saved=await env.DB.prepare("UPDATE sessions SET payload=?,refresh_lock=0 WHERE id=? AND refresh_lock=? RETURNING id").bind(await seal(env,id,t),id,lock).first();if(!saved)throw new HttpError(401,"Session expired")}catch(e){if(e.status===401||e.status===403||e instanceof AuthFailure)await env.DB.prepare("DELETE FROM sessions WHERE id=? AND refresh_lock=?").bind(id,lock).run();else await env.DB.prepare("UPDATE sessions SET refresh_lock=0 WHERE id=? AND refresh_lock=?").bind(id,lock).run();throw e}}return {id,token:t.access}}

const DIGEST_REPO="Hoptune/astro-ph-digest",DEEPSEEK_WORKFLOW="deepseek-alternative.yml";
const actionsPath="/repos/"+DIGEST_REPO+"/actions/workflows/"+DEEPSEEK_WORKFLOW;
const MODELS=new Set(["deepseek-flash","deepseek-v4-pro"]);
function validDate(date){if(typeof date!=="string"||!/^\d{4}-\d{2}-\d{2}$/.test(date))return false;const d=new Date(date+"T00:00:00Z");return Number.isFinite(d.getTime())&&d.toISOString().slice(0,10)===date&&date<=new Date().toISOString().slice(0,10)}
// Diagnose the installation associated with the actual user OAuth token.
async function installationDiagnosis(token){
  const get=async path=>{
    const r=await fetch("https://api.github.com"+path,{redirect:"manual",headers:{"Authorization":"Bearer "+token,"Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28","User-Agent":"astro-ph-digest-auth"}});
    if(!r.ok)throw Error("installation-check");
    return r.json();
  };
  try{
    const data=await get("/user/installations?per_page=100");
    if(!Array.isArray(data.installations))return "installation-check-unavailable";
    const own=data.installations.filter(i=>String(i.account?.id)==="37148006");
    if(!own.length)return "no-owner-installation";
    for(const i of own){
      if(!Number.isSafeInteger(i.id)||i.id<=0)continue;
      if(i.suspended_at)return "installation-suspended";
      for(let page=1;page<=10;page++){
        const result=await get("/user/installations/"+i.id+"/repositories?per_page=100&page="+page);
        if(!Array.isArray(result.repositories))return "installation-check-unavailable";
        if(result.repositories.some(r=>key(r.full_name||"")===key(DIGEST_REPO)))return i.permissions?.actions==="write"?"actions-write-confirmed":i.permissions?.actions==="read"?"actions-read-only":i.permissions?"actions-not-granted":"installation-permissions-unavailable";
        if(result.repositories.length<100)break;
        if(page===10)return "installation-check-unavailable";
      }
    }
    return "digest-repository-not-installed";
  }catch{return "installation-check-unavailable"}
}

async function actionsRequest(token,path,body){
  let r;try{r=await fetch("https://api.github.com"+path,{method:body?"POST":"GET",redirect:"manual",headers:{"Authorization":"Bearer "+token,"Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2026-03-10","User-Agent":"astro-ph-digest-auth",...(body?{"Content-Type":"application/json"}:{})},...(body?{body:JSON.stringify(body)}:{})})}catch{throw new HttpError(502,"GitHub Actions unavailable; check recent runs before retrying.")}
  if(r.status===401)throw new HttpError(401,"Sign in again.");
  if(r.status===403||r.status===404){const diagnosis=await installationDiagnosis(token);throw new HttpError(403,"GitHub Actions "+(body?"dispatch":"run-list")+" HTTP "+r.status+"; diagnostic: "+diagnosis+".") }
  if(!r.ok)throw new HttpError(502,"GitHub Actions request failed; check recent runs before retrying.");
  if(r.status===204)return null;
  try{return await r.json()}catch{throw new HttpError(502,"Unexpected GitHub Actions response; check recent runs before retrying.")}
}
async function recentDeepseek(env,token){
  const data=await actionsRequest(token,actionsPath+"/runs?branch=main&event=workflow_dispatch&actor="+encodeURIComponent(env.OWNER)+"&per_page=10");
  if(!Array.isArray(data?.workflow_runs))throw new HttpError(502,"Invalid workflow response");
  return data.workflow_runs.filter(r=>Number.isSafeInteger(r.id)&&r.id>0&&String(r.actor?.id)===String(env.OWNER_ID)&&r.event==="workflow_dispatch"&&r.head_branch==="main").map(r=>({id:r.id,title:String(r.display_title||"DeepSeek alternative").slice(0,200),status:String(r.status||"unknown"),conclusion:r.conclusion?String(r.conclusion):null,created_at:String(r.created_at||""),url:"https://github.com/"+DIGEST_REPO+"/actions/runs/"+r.id}));
}
async function verifyDate(date){
  let r;try{r=await fetch("https://raw.githubusercontent.com/"+DIGEST_REPO+"/arxiv-ingest/ingest/"+date+"/manifest.json",{redirect:"manual",headers:{"Accept":"application/json"}})}catch{throw new HttpError(502,"Unable to verify the official ingestion archive.")}
  if(r.status===404)return false; // Workflow attempts official recent-list recovery for unarchived dates.
  if(!r.ok)throw new HttpError(502,"Unable to verify the official ingestion archive.");
  let m;try{m=await r.json()}catch{throw new HttpError(502,"Invalid ingestion manifest.")}
  if(m.date!==date||m.source_policy!=="official arXiv only"||m.complete_astro_ph!==true||!Number.isInteger(m.paper_count)||m.paper_count<1||!Array.isArray(m.files)||!m.files.length)throw new HttpError(422,"No complete verified announcement for this date.");
}
async function dispatchDeepseek(env,req,token){
  const raw=await req.text();if(raw.length>512)throw new HttpError(413,"Request too large");
  let data;try{data=JSON.parse(raw)}catch{}
  if(!data||!validDate(data.date)||!MODELS.has(data.model)||Object.keys(data).some(k=>k!=="date"&&k!=="model"))throw new HttpError(400,"Choose a valid announcement date and supported DeepSeek model.");
  await verifyDate(data.date);
  // Persistent global cooldown prevents simultaneous dispatches from different tabs/sessions.
  const t=now(),guard=await env.DB.prepare("INSERT INTO deepseek_dispatch_guard (id,until_ts) VALUES (1,?) ON CONFLICT(id) DO UPDATE SET until_ts=excluded.until_ts WHERE deepseek_dispatch_guard.until_ts<=? RETURNING id").bind(t+60,t).first();
  if(!guard)throw new HttpError(429,"A request was just submitted. Check recent runs before retrying.");
  const runs=await recentDeepseek(env,token);
  if(runs.some(r=>r.status!=="completed"))throw new HttpError(409,"A DeepSeek run is already active. Wait for it to complete.");
  const result=await actionsRequest(token,actionsPath+"/dispatches",{ref:"main",inputs:{date:data.date,model:data.model}});
  const id=Number.isSafeInteger(result?.workflow_run_id)&&result.workflow_run_id>0?result.workflow_run_id:null;
  return {accepted:true,id,url:id?"https://github.com/"+DIGEST_REPO+"/actions/runs/"+id:"https://github.com/"+DIGEST_REPO+"/actions/workflows/"+DEEPSEEK_WORKFLOW};
}

const GPT_BASE="chatgpt-requests",GPT_HEAD="chatgpt-request-signal";
const gptPath="/repos/"+DIGEST_REPO+"/pulls";
async function gptRequest(token,path,body){
  let r;try{r=await fetch("https://api.github.com"+path,{method:body?"POST":"GET",redirect:"manual",headers:{"Authorization":"Bearer "+token,"Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28","User-Agent":"astro-ph-digest-auth",...(body?{"Content-Type":"application/json"}:{})},...(body?{body:JSON.stringify(body)}:{})})}catch{throw new HttpError(502,"GitHub request unavailable. Check open requests before retrying.")}
  if(r.status===401)throw new HttpError(401,"Sign in again.");
  if(r.status===403||r.status===404)throw new HttpError(403,"Check GitHub App Pull requests read/write permission and installation on astro-ph-digest.");
  if(r.status===422)throw new HttpError(409,"A request may already be open, or the request branches are unavailable. Check open requests.");
  if(!r.ok)throw new HttpError(502,"GitHub request failed. Check open requests before retrying.");
  try{return await r.json()}catch{throw new HttpError(502,"Invalid GitHub response")}
}
function gptInfo(p,env){
  const m=/^Astro-ph GPT request: (\d{4}-\d{2}-\d{2})$/.exec(p?.title||"");
  if(!m||!validDate(m[1])||String(p.user?.id)!==String(env.OWNER_ID)||key(p.user?.login||"")!==key(env.OWNER)||p.base?.ref!==GPT_BASE||p.head?.ref!==GPT_HEAD||key(p.base?.repo?.full_name||"")!==key(DIGEST_REPO)||key(p.head?.repo?.full_name||"")!==key(DIGEST_REPO)||p.state!=="open"||p.draft!==false||!Number.isSafeInteger(p.number)||p.number<=0)return null;
  return {number:p.number,date:m[1],url:"https://github.com/"+DIGEST_REPO+"/pull/"+p.number};
}
async function pendingGpt(env,token){
  const rows=await gptRequest(token,gptPath+"?state=open&base="+GPT_BASE+"&head="+encodeURIComponent(env.OWNER+":"+GPT_HEAD)+"&per_page=10");
  if(!Array.isArray(rows))throw new HttpError(502,"Invalid GitHub response");
  if(rows.length>1||rows.some(p=>!gptInfo(p,env)))throw new HttpError(409,"Unexpected request pull request; inspect GitHub manually.");
  return rows.length?gptInfo(rows[0],env):null;
}
async function dispatchGpt(env,req,token){
  const raw=await req.text();if(raw.length>256)throw new HttpError(413,"Request too large");
  let d;try{d=JSON.parse(raw)}catch{}
  if(!d||!validDate(d.date)||Object.keys(d).length!==1)throw new HttpError(400,"Choose a valid announcement date.");
  if(await verifyDate(d.date)===false)throw new HttpError(422,"This date has no verified archived announcement. ChatGPT requests currently require the collector archive.");
  if(await pendingGpt(env,token))throw new HttpError(409,"A ChatGPT request is already open. Complete or close it before submitting another.");
  // GitHub enforces one open PR for the fixed branch pair, including concurrent submissions.
  const p=await gptRequest(token,gptPath,{title:"Astro-ph GPT request: "+d.date,head:GPT_HEAD,base:GPT_BASE,draft:false,body:"Owner-requested digest generation or regeneration. Read PROJECT_SPEC.md from main. This pull request is a signal only; do not merge."});
  const info=gptInfo(p,env);
  if(!info||info.date!==d.date)throw new HttpError(502,"Request identity not confirmed. Inspect open requests before retrying.");
  return {accepted:true,request:info};
}

export async function handle(req,env){const url=new URL(req.url),method=req.method;try{if(url.origin!==env.AUTH_ORIGIN)return json(env,req,{error:"Invalid host"},404);if(url.pathname==="/health"&&method==="GET")return json(env,req,{ok:true});if(url.pathname==="/login"&&method==="GET")return await start(env,req);if(url.pathname==="/callback"&&method==="GET")return await callback(env,req,url);if(req.headers.get("Origin")!==env.PORTAL_ORIGIN)throw new HttpError(403,"Invalid origin");if(method==="OPTIONS"){const h=headers(env,req);h.set("Access-Control-Allow-Methods","GET, POST, OPTIONS");h.set("Access-Control-Allow-Headers","Content-Type");return new Response(null,{status:204,headers:h})}if(method==="POST"&&!(req.headers.get("Content-Type")||"").toLowerCase().startsWith("application/json"))throw new HttpError(415,"JSON required");if(url.pathname==="/logout"&&method==="POST"){const sid=cookie(req,SESSION);if(sid)await env.DB.prepare("DELETE FROM sessions WHERE id=?").bind(await hash(sid)).run();return json(env,req,{ok:true},200,[setCookie(SESSION,"",0)])}if(url.pathname==="/session"&&method==="GET"){const s=await session(env,req);const login=await assertOwner(env,s.token);return json(env,req,{connected:true,login,...await readFeedback(env,s.token)})}if(url.pathname==="/deepseek/runs"&&method==="GET"){const s=await session(env,req);await assertOwner(env,s.token);return json(env,req,{runs:await recentDeepseek(env,s.token)})}if(url.pathname==="/deepseek/dispatch"&&method==="POST"){const s=await session(env,req);await assertOwner(env,s.token);return json(env,req,await dispatchDeepseek(env,req,s.token),202)}if(url.pathname==="/chatgpt/request"&&method==="GET"){const s=await session(env,req);await assertOwner(env,s.token);return json(env,req,{request:await pendingGpt(env,s.token)})}if(url.pathname==="/chatgpt/request"&&method==="POST"){const s=await session(env,req);await assertOwner(env,s.token);return json(env,req,await dispatchGpt(env,req,s.token),202)}if(url.pathname==="/feedback"&&method==="POST"){const s=await session(env,req);await assertOwner(env,s.token);const raw=await req.text();if(raw.length>2048)throw new HttpError(413,"Feedback too large");let event;try{event=normalizeEvent(JSON.parse(raw))}catch{}if(!event)throw new HttpError(400,"Invalid feedback");const c=await github(s.token,issue(env),{method:"POST",body:JSON.stringify({body:JSON.stringify({...event,date:new Date().toISOString()})})});if(key(c.user?.login||"")!==key(env.OWNER))throw new HttpError(502,"Feedback author mismatch");return json(env,req,{ok:true})}throw new HttpError(404,"Not found")}catch(e){const status=e instanceof HttpError?e.status:500;return json(env,req,{error:e instanceof HttpError?e.message:"Authentication service unavailable"},status,status===401?[setCookie(SESSION,"",0)]:[])}}
export default {fetch:handle};
