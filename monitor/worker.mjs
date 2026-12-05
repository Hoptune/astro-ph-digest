const REPO = "Hoptune/astro-ph-digest";
const LISTING = "https://arxiv.org/list/astro-ph/new";
const POINTER = "https://raw.githubusercontent.com/Hoptune/astro-ph-digest/arxiv-ingest/ingest/latest.json";
const API = "https://api.github.com";
const MONTHS = {Jan:"01",Feb:"02",Mar:"03",Apr:"04",May:"05",Jun:"06",Jul:"07",Aug:"08",Sep:"09",Oct:"10",Nov:"11",Dec:"12"};

export function parseAnnouncementDate(html) {
  const visibleText = html.replace(/<[^>]*>/g," ").replace(/&nbsp;|&#160;/gi," ");
  const match = visibleText.match(/Showing new listings for\s+([A-Za-z]+,\s+\d{1,2}\s+[A-Za-z]+\s+\d{4})/i);
  if (!match) throw new Error("Official aggregate listing has no recognizable announcement date");
  const date = match[1].match(/^[A-Za-z]+,\s+(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})$/);
  if (!date || !MONTHS[date[2].slice(0,3)]) throw new Error("Unrecognized official announcement date");
  return `${date[3]}-${MONTHS[date[2].slice(0,3)]}-${date[1].padStart(2,"0")}`;
}

export function shouldDispatch(announcedDate, latestDate) {
  return announcedDate > latestDate;
}

function dayNumber(iso) {
  const m = iso.match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (!m) throw new Error("Invalid ISO announcement date");
  return Date.UTC(Number(m[1]), Number(m[2])-1, Number(m[3])) / 86400000;
}

function b64url(bytes) {
  let binary = "";
  for (const b of new Uint8Array(bytes)) binary += String.fromCharCode(b);
  return btoa(binary).replace(/=/g,"").replace(/\+/g,"-").replace(/\//g,"_");
}

function encodeJson(value) {
  return b64url(new TextEncoder().encode(JSON.stringify(value)));
}

async function appJwt(env) {
  const now = Math.floor(Date.now()/1000);
  const header = encodeJson({alg:"RS256",typ:"JWT"});
  const payload = encodeJson({iat:now-60,exp:now+540,iss:String(env.GITHUB_APP_ID)});
  const unsigned = header + "." + payload;
  const pem = env.GITHUB_APP_PRIVATE_KEY.replace(/-----[^-]+-----/g,"").replace(/\s/g,"");
  const der = Uint8Array.from(atob(pem), c => c.charCodeAt(0));
  const key = await crypto.subtle.importKey("pkcs8",der,{name:"RSASSA-PKCS1-v1_5",hash:"SHA-256"},false,["sign"]);
  const signature = await crypto.subtle.sign("RSASSA-PKCS1-v1_5",key,new TextEncoder().encode(unsigned));
  return unsigned + "." + b64url(signature);
}

async function installationToken(env) {
  for (const key of ["GITHUB_APP_ID","GITHUB_INSTALLATION_ID","GITHUB_APP_PRIVATE_KEY"])
    if (!env[key]) throw new Error(`Missing Worker secret: ${key}`);
  const jwt = await appJwt(env);
  const response = await fetch(`${API}/app/installations/${env.GITHUB_INSTALLATION_ID}/access_tokens`,{
    method:"POST",headers:{Authorization:`Bearer ${jwt}`,Accept:"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28"}
  });
  if (!response.ok) throw new Error(`GitHub App token exchange failed: HTTP ${response.status}`);
  return (await response.json()).token;
}

export async function checkAndDispatch(env, fetcher=fetch, now=new Date()) {
  const listingResponse = await fetcher(LISTING,{headers:{"Cache-Control":"no-cache","User-Agent":"astro-ph-digest-announcement-monitor/1.0"}});
  if (!listingResponse.ok) throw new Error(`Official arXiv listing failed: HTTP ${listingResponse.status}`);
  const finalHost = new URL(listingResponse.url || LISTING).hostname;
  if (finalHost !== "arxiv.org") throw new Error("Official arXiv listing redirected to an unapproved host");
  const announced = parseAnnouncementDate(await listingResponse.text());
  const pointerResponse = await fetcher(POINTER,{headers:{"Cache-Control":"no-cache"}});
  if (!pointerResponse.ok) throw new Error(`Verified ingestion pointer unavailable: HTTP ${pointerResponse.status}`);
  const pointer = await pointerResponse.json();
  if (pointer.source_policy !== "official arXiv only" || pointer.complete_astro_ph !== true || !pointer.date)
    throw new Error("Latest ingestion pointer is not a verified official manifest");
  const delta = dayNumber(announced)-dayNumber(pointer.date);
  const age = dayNumber(now.toISOString().slice(0,10))-dayNumber(announced);
  if (age < -1 || age > 7) throw new Error(`Official announcement date is stale or in the future: ${announced}`);
  if (delta <= 0) return {status:"current",announced,latest:pointer.date};
  const token = await installationToken(env);
  const dispatch = await fetcher(`${API}/repos/${REPO}/dispatches`,{
    method:"POST",headers:{Authorization:`Bearer ${token}`,Accept:"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28","Content-Type":"application/json"},
    body:JSON.stringify({event_type:"arxiv-announcement",client_payload:{announcement_date:announced}})
  });
  if (dispatch.status !== 204) throw new Error(`GitHub repository_dispatch failed: HTTP ${dispatch.status}: ${(await dispatch.text()).slice(0,300)}`);
  return {status:"dispatched",announced,latest:pointer.date};
}

export default {
  async scheduled(_event, env, ctx) {
    ctx.waitUntil(checkAndDispatch(env).then(result => console.log(JSON.stringify(result))).catch(error => console.error("arXiv monitor error:",error.message)));
  },
  async fetch() {
    return new Response("astro-ph announcement monitor is active; polling runs on its Cloudflare Cron Trigger.",{headers:{"content-type":"text/plain; charset=utf-8"}});
  }
};
