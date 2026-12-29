'use strict';
const $=id=>document.getElementById(id), node=(tag,text,cls)=>{const n=document.createElement(tag);if(text!=null)n.textContent=text;if(cls)n.className=cls;return n};
let cfg,dates=[],current=null,sessionConnected=false,accountChecking=true,epoch=0,likedOnly=false,votes=new Map(),follows=new Map(),cache=new Map(),busy=false,expandedAbstracts=new Set();
let feedbackQueue=Promise.resolve(),pendingWrites=0,voteSeq=new Map(),followSeq=new Map();
let canonicalProviders=new Map();
const key=s=>s.normalize('NFKC').trim().toLowerCase().replace(/\s+/g,' ');
const pid=s=>String(s).replace(/v\d+$/,'');
const status=s=>$('status').textContent=s;
async function json(url){const r=await fetch(url,{cache:'no-store'});if(!r.ok)throw Error('HTTP '+r.status);return r.json()}
function canonicalLabel(d,report){
  const p=report?.provider||canonicalProviders.get(d);
  return p==='antigravity'?'Antigravity (Gemini)':'ChatGPT';
}
function disconnect(){
  const wasLiked=likedOnly;
  epoch++;sessionConnected=false;votes.clear();follows.clear();voteSeq.clear();followSeq.clear();pendingWrites=0;
  likedOnly=false;$('liked').setAttribute('aria-pressed','false');
  updateAccount();
  if(wasLiked)render();
  else syncOwnerControls();
}
function authBase(){if(!cfg?.authBase)return '';try{const u=new URL(cfg.authBase);return u.origin==='https://auth.zwshao.com'&&u.pathname==='/'?u.origin:''}catch{return ''}}
function connected(){return sessionConnected}
function updateAccount(){const b=$('account-button'),out=$('disconnect');if(!b)return;b.disabled=accountChecking||busy||!authBase();b.dataset.connected=String(connected());b.textContent=accountChecking?'Checking sign-in…':connected()?'✓ Signed in as '+cfg.owner:authBase()?'Sign in with GitHub':'Sign-in unavailable';b.title=connected()?'Show sign-out option':'Sign in to save private feedback';if(!connected()){out.hidden=true;b.setAttribute('aria-expanded','false')}out.disabled=busy||accountChecking;$('liked').hidden=!connected();updateDeepseek()}
async function sessionApi(path,opts={}){const base=authBase();if(!base)throw Error('GitHub sign-in is not configured');const r=await fetch(base+path,{...opts,credentials:'include',cache:'no-store',headers:{...(opts.body?{'Content-Type':'application/json'}:{})}});if(!r.ok){let message='Authentication service HTTP '+r.status;try{const data=await r.json();if(typeof data.error==='string')message=data.error}catch{}const e=Error(message);e.status=r.status;throw e}return r.json()}

let deepseekBusy=false,deepseekTimer=null,deepseekPendingUntil=0,deepseekActive=false;
function updateDeepseek(){
  const panel=$('generation-panel');if(!panel)return;
  $('generation-toggle').hidden=!connected();
  if(!connected()){if(panel.open)panel.close();$('generation-toggle').setAttribute('aria-expanded','false');clearTimeout(deepseekTimer);deepseekTimer=null;deepseekPendingUntil=0;deepseekActive=false;$('deepseek-runs').replaceChildren();$('deepseek-status').textContent='';$('deepseek-result').hidden=true}
  updateGenerationSubmit();
}
function deepseekError(e){if(e.status===401){disconnect();status('Please sign in again.');return} $('deepseek-status').textContent=e.message}
async function refreshDeepseek(){
  clearTimeout(deepseekTimer);deepseekTimer=null;
  if(!connected()||!$('generation-panel').open)return;
  const e=epoch;
  try{
    const result=await sessionApi('/deepseek/runs');
    if(e!==epoch||!connected())return;
    const runs=Array.isArray(result.runs)?result.runs:[];
    await refreshArchive();if(e!==epoch||!connected())return;
    deepseekActive=runs.some(r=>r.status!=='completed');
    const list=$('deepseek-runs');list.replaceChildren();
    for(const run of runs){
      if(!Number.isSafeInteger(run.id)||run.id<=0)continue;
      const li=node('li'),a=node('a',run.title||'DeepSeek alternative');a.href='https://github.com/Hoptune/astro-ph-digest/actions/runs/'+run.id;a.target='_blank';a.rel='noopener noreferrer';
      const label=run.status==='completed'?(run.conclusion==='success'?'Completed · View result':run.conclusion||'Completed'):(run.status==='in_progress'?'Running':run.status==='queued'?'Queued':run.status);
      li.append(a,node('span',' · '+label,'muted'));if(run.status==='completed'&&run.conclusion==='success'&&deepseekReports.some(r=>r.run_id===run.id)){const view=node('button','Read digest','tab');view.type='button';view.onclick=()=>viewArchivedRun(run.id);li.append(document.createTextNode(' '),view)}list.append(li);
    }
    if(!runs.length)list.append(node('li','No recent DeepSeek runs.','muted'));
    if($('generation-panel').open&&(deepseekActive||Date.now()<deepseekPendingUntil))deepseekTimer=setTimeout(refreshDeepseek,10000);
  }catch(err){if(e===epoch&&connected())deepseekError(err)}
  finally{if(e===epoch)updateDeepseek()}
}
async function startDeepseek(event){
  event.preventDefault();
  if(!connected()||deepseekBusy||deepseekActive||Date.now()<deepseekPendingUntil)return;
  const date=$('generation-date').value,model=$('generation-model').value,e=epoch;
  if(!date||!['deepseek-flash','deepseek-v4-pro'].includes(model))return;
  deepseekBusy=true;deepseekPendingUntil=Date.now()+60000;updateDeepseek();
  $('deepseek-status').textContent='Submitting request…';$('deepseek-result').hidden=true;
  try{
    const data=await sessionApi('/deepseek/dispatch',{method:'POST',body:JSON.stringify({date,model})});
    if(e!==epoch||!connected())return;
    if(!data.accepted)throw Error('GitHub did not confirm acceptance. Check recent runs before retrying.');
    $('deepseek-status').textContent='Request accepted by GitHub. The canonical archive is unchanged.';
    const a=$('deepseek-result');a.href=Number.isSafeInteger(data.id)&&data.id>0?'https://github.com/Hoptune/astro-ph-digest/actions/runs/'+data.id:'https://github.com/Hoptune/astro-ph-digest/actions/workflows/deepseek-alternative.yml';a.hidden=false;
  }catch(err){if(e===epoch&&connected())deepseekError(err)}
  finally{if(e===epoch){deepseekBusy=false;updateDeepseek();refreshDeepseek()}else deepseekBusy=false}
}

async function restoreSession(){
  if(!authBase()){accountChecking=false;updateAccount();return;}
  const e=epoch;
  try{
    const data=await sessionApi('/session');
    if(e!==epoch)return;
    if(!data.connected||key(data.login)!==key(cfg.owner))throw Error('Owner session verification failed');
    sessionConnected=true;
    votes=new Map(data.votes);
    follows=new Map(data.follows);
    updateAccount();
    syncOwnerControls();
  }catch(err){if(e===epoch&&err.status!==401)status('GitHub sign-in unavailable. Please try again.')}
  finally{accountChecking=false;updateAccount()}
}
async function signOut(){if(busy||!connected())return;busy=true;updateAccount();try{await sessionApi('/logout',{method:'POST',body:'{}'});disconnect();status('Signed out.')}catch{status('Could not end the server session. Try signing out again.')}finally{busy=false;updateAccount()}}

function syncVoteButtons(id){
  const v=votes.get(id)||0;
  for(const b of document.querySelectorAll('button[data-vote-id]')){
    if(b.dataset.voteId!==id)continue;
    b.setAttribute('aria-pressed',String(Number(b.dataset.voteVal)===v));
  }
}
function syncAuthorButtons(aid){
  const on=!!follows.get(aid);
  for(const b of document.querySelectorAll('button[data-author-key]')){
    if(b.dataset.authorKey!==aid)continue;
    b.setAttribute('aria-pressed',String(on));
    b.textContent=(on?'✓ ':'+ ')+b.dataset.authorName;
  }
}
function buildOwnerActions(p){
  const actions=node('div',null,'owner-actions'),id=pid(p.id),v=votes.get(id)||0;
  const up=button('Like',v===1,()=>vote(p,1)),down=button('Dislike',v===-1,()=>vote(p,-1));
  up.className=down.className='tab';
  up.dataset.voteId=down.dataset.voteId=id;
  up.dataset.voteVal='1';down.dataset.voteVal='-1';
  actions.append(up,down);
  const authors=node('details',null,'follow');authors.append(node('summary','Follow or unfollow authors'));const names=node('div',null,'actions');
  for(const name of p.authors||[]){
    const aid=key(name),on=!!follows.get(aid);
    const b=button((on?'✓ ':'+ ')+name,on,()=>follow(name));
    b.className='tab author';b.dataset.authorKey=aid;b.dataset.authorName=name;
    names.append(b);
  }
  authors.append(names);actions.append(authors);
  return actions;
}
function syncOwnerControls(){
  const cards=document.querySelectorAll('#papers article');
  if(!cards.length)return;
  if(!connected()){
    for(const card of cards)card.querySelector('.owner-actions')?.remove();
    return;
  }
  const byId=new Map((current?.papers||[]).map(p=>[pid(p.id),p]));
  for(const card of cards){
    const id=card.id.replace(/^paper-/,'');
    const existing=card.querySelector('.owner-actions');
    if(existing){
      syncVoteButtons(id);
      for(const b of existing.querySelectorAll('button[data-author-key]'))syncAuthorButtons(b.dataset.authorKey);
    }else{
      const p=byId.get(id);
      if(p)card.append(buildOwnerActions(p));
    }
  }
}
function enqueueFeedback(payload,onError){
  const e=epoch;
  pendingWrites++;
  status('Saving feedback…');
  feedbackQueue=feedbackQueue.then(async()=>{
    if(e!==epoch||!connected())return;
    try{
      await sessionApi('/feedback',{method:'POST',body:JSON.stringify(payload)});
    }catch(err){
      if(e===epoch){
        if(err.status===401)disconnect();
        else onError();
        status('Feedback not saved: '+err.message);
      }
      return;
    }finally{
      if(e===epoch)pendingWrites=Math.max(0,pendingWrites-1);
    }
    if(e===epoch&&pendingWrites===0)status('Feedback saved privately.');
  });
}
function vote(p,v){
  if(!connected()){status('Sign in to save feedback.');return}
  const id=pid(p.id),prev=votes.get(id)||0,next=prev===v?0:v;
  const seq=(voteSeq.get(id)||0)+1;voteSeq.set(id,seq);
  votes.set(id,next);
  syncVoteButtons(id);
  enqueueFeedback({type:'astro-feedback-v1',arxiv_id:id,vote:next},()=>{
    if(voteSeq.get(id)===seq){votes.set(id,prev);syncVoteButtons(id)}
  });
}
function follow(a){
  if(!connected()){status('Sign in to save feedback.');return}
  const aid=key(a),prev=!!follows.get(aid),next=!prev;
  const seq=(followSeq.get(aid)||0)+1;followSeq.set(aid,seq);
  follows.set(aid,next);
  syncAuthorButtons(aid);
  enqueueFeedback({type:'astro-follow-v1',author:a,follow:next},()=>{
    if(followSeq.get(aid)===seq){follows.set(aid,prev);syncAuthorButtons(aid)}
  });
}

const ARCHIVE='https://raw.githubusercontent.com/Hoptune/astro-ph-digest/deepseek-reports/deepseek/';
const PROVIDERS={'deepseek-flash':'DeepSeek Flash','deepseek-v4-pro':'DeepSeek V4 Pro'};
const dailyRoot='https://raw.githubusercontent.com/Hoptune/astro-ph-digest/main/daily/';
async function dailyJSON(name){
  try{
    const r=await fetch(dailyRoot+name,{cache:'no-store',signal:AbortSignal.timeout(10000)});
    if(r.ok)return await r.json();
  }catch{}
  return json('daily/'+name);
}
let dailyDates=[],antigravityDates=[],gptDates=[],deepseekReports=[],loadEpoch=0,archiveUnavailable=false,archiveReady=false,reportLoading=false,reportLoadFailed=false;
function validReportDate(d){return typeof d==='string'&&/^\d{4}-\d{2}-\d{2}$/.test(d)}
function reportEntries(d){const entries=[];if(antigravityDates.includes(d))entries.push({date:d,key:'antigravity',label:'Antigravity (Gemini)'});if(gptDates.includes(d))entries.push({date:d,key:'gpt',label:canonicalLabel(d)});if(dailyDates.includes(d))entries.push({date:d,key:'daily',label:'arXiv · automatic'});const seen=new Set();for(const r of deepseekReports.filter(r=>r.date===d).sort((a,b)=>b.run_id-a.run_id)){if(seen.has(r.model))continue;seen.add(r.model);entries.push({...r,key:'deepseek:'+r.run_id,label:PROVIDERS[r.model]+(r.scope==='legacy-extended'?' · Legacy coverage':'')})}return entries}
function selectedEntry(){return reportEntries($('date').value).find(r=>r.key===$('provider').value)}
function rebuildSelectors(preferredDate=$('date').value,preferredProvider=$('provider').value){
  dates=[...new Set([...antigravityDates,...gptDates,...dailyDates,...deepseekReports.map(r=>r.date)])].sort().reverse();
  const d=$('date'),p=$('provider');d.replaceChildren();
  for(const date of dates){const o=node('option',fmtDate(date,'short'));o.value=date;d.append(o)}
  if(dates.includes(preferredDate))d.value=preferredDate;else if(antigravityDates.length)d.value=antigravityDates[0];else if(gptDates.length)d.value=gptDates[0];else if(dates.length)d.value=dates[0];
  p.replaceChildren();for(const entry of reportEntries(d.value)){const o=node('option',entry.label);o.value=entry.key;p.append(o)}
  if([...p.options].some(o=>o.value===preferredProvider))p.value=preferredProvider;
  d.disabled=!dates.length;p.disabled=!p.options.length;
  $('report-controls').hidden=!dates.length;
}
async function refreshArchive(){
  try{
    const data=await json(ARCHIVE+'index.json');
    if(data.version!==1||!Array.isArray(data.reports))throw Error('Invalid DeepSeek archive index');
    const seen=new Set();deepseekReports=data.reports.slice().sort((a,b)=>(b?.run_id||0)-(a?.run_id||0)).filter(r=>r&&validReportDate(r.date)&&Object.hasOwn(PROVIDERS,r.model)&&Number.isSafeInteger(r.run_id)&&r.run_id>0&&['standard','legacy-extended'].includes(r.scope)&&!seen.has(r.date+'|'+r.model)&&seen.add(r.date+'|'+r.model));
    archiveUnavailable=false;
  }catch{archiveUnavailable=true}
  const before=$('date').value+'|'+$('provider').value;
  rebuildSelectors();
  const valid=new Set(dates.flatMap(reportEntries).map(r=>r.date+'|'+r.key));
  for(const k of cache.keys())if(!valid.has(k))cache.delete(k);
  archiveReady=true;
  if(before!==$('date').value+'|'+$('provider').value||(!current&&selectedEntry()&&!reportLoading))await load();
  else if(!dates.length)render();
  $('archive-status').textContent=archiveUnavailable?'DeepSeek archive temporarily unavailable; canonical reports remain available.':'';
}
async function getReport(entry){
  if(!entry)throw Error('No report selected');
  const id=entry.date+'|'+entry.key;
  if(!cache.has(id)){
    const url=entry.key==='antigravity'?'reports/antigravity/'+encodeURIComponent(entry.date)+'.json':entry.key==='gpt'?'reports/'+encodeURIComponent(entry.date)+'.json':ARCHIVE+entry.date+'/'+entry.model+'/'+entry.run_id+'.json';
    const r=entry.key==='daily'?await dailyJSON(entry.date+'.json'):await json(url);
    if(r.date!==entry.date||!Array.isArray(r.papers)||(entry.key==='antigravity'&&r.provider!=='antigravity')||(entry.key==='daily'&&r.provider!=='arxiv')||(entry.key.startsWith('deepseek:')&&(r.provider!=='deepseek'||r.model!==entry.model||r.run_id!==entry.run_id)))throw Error('Report identity mismatch');
    if(entry.key==='gpt'&&r.provider==='antigravity'){
      canonicalProviders.set(entry.date,'antigravity');
      const opt=$('provider')?.querySelector('option[value="gpt"]');
      if(opt&&$('date').value===entry.date)opt.textContent='Antigravity (Gemini)';
    }
    cache.set(id,r);
  }
  return cache.get(id);
}
async function load(){
  const e=++loadEpoch,entry=selectedEntry();current=null;reportLoading=!!entry;reportLoadFailed=false;render();
  if(!entry)return;
  try{const r=await getReport(entry);if(e===loadEpoch){current=r;reportLoading=false;render()}}catch(err){if(e===loadEpoch){reportLoading=false;reportLoadFailed=true;status('Could not load selected report: '+err.message);render()}}
}
async function viewArchivedRun(id){
  await refreshArchive();const entry=deepseekReports.find(r=>r.run_id===id);
  if(!entry){$('deepseek-status').textContent='Report is not in the archive yet. Refresh shortly or open the workflow artifact.';return}
  likedOnly=false;$('liked').setAttribute('aria-pressed','false');$('search').value='';area='';
  closeGeneration();rebuildSelectors(entry.date,'deepseek:'+id);await load();$('summary').scrollIntoView({block:'start'});
}
function button(text,active,fn){const b=node('button',text);b.type='button';b.setAttribute('aria-pressed',String(active));b.onclick=fn;return b}
function renderPaperMath(root){
  if(typeof window.renderMathInElement!=='function')return;
  try{
    window.renderMathInElement(root,{
      delimiters:[
        {left:'$$',right:'$$',display:true},
        {left:'\\[',right:'\\]',display:true},
        {left:'\\(',right:'\\)',display:false},
        {left:'$',right:'$',display:false}
      ],
      ignoredTags:['script','noscript','style','textarea','pre','code','option','button'],
      ignoredClasses:['katex','katex-display','katex-error'],
      throwOnError:false,strict:false,trust:false,maxExpand:500,maxSize:20,
      macros:{'\\AAng':'\\text{\\AA}'},
      errorCallback:(message)=>console.warn('Math rendering:',message)
    });
  }catch(error){console.warn('Math rendering unavailable:',error.message)}
}
const SECTIONS=['Cosmology & Galaxies','Stellar Evolution & Chemical Abundances','Other noteworthy papers'];
const AUTHOR_PREVIEW=8;
let area='';
const absUrl=id=>'https://arxiv.org/abs/'+encodeURIComponent(pid(id));
const pdfUrl=id=>'https://arxiv.org/pdf/'+encodeURIComponent(pid(id));
function fmtDate(d,style='long'){if(!/^\d{4}-\d{2}-\d{2}$/.test(d||''))return d||'';const t=new Date(d+'T00:00:00Z');return t.toLocaleDateString('en-GB',style==='long'?{weekday:'long',day:'numeric',month:'long',year:'numeric',timeZone:'UTC'}:{day:'numeric',month:'short',year:'numeric',timeZone:'UTC'})}
function extLink(text,href,cls){const a=node('a',text,cls);a.href=href;a.target='_blank';a.rel='noopener noreferrer';return a}
function authorText(authors){if(authors.length<=AUTHOR_PREVIEW+2)return authors.join(', ');return authors.slice(0,AUTHOR_PREVIEW).join(', ')+', et al. (+'+(authors.length-AUTHOR_PREVIEW)+')'}
function renderTabs(pool){const box=$('section-tabs');box.replaceChildren();
  for(const [value,label] of [['','All areas'],...SECTIONS.map(s=>[s,s])]){const n=value?pool.filter(p=>p.section===value).length:pool.length;if(value&&!n&&area!==value)continue;
    const b=node('button',label,'tab');b.type='button';b.setAttribute('aria-pressed',String(area===value));b.append(node('span',' '+n,'count'));b.onclick=()=>{area=value;render()};box.append(b)}}
function renderSummary(s,items){
  const block=node('section',null,'block');
  if(likedOnly){block.append(node('h2','Liked papers'));const d=node('div',null,'indent');d.append(node('p',items.length+' saved paper'+(items.length===1?'':'s')+' across the archive.','meta'));block.append(d);s.append(block);return}
  const papers=current.papers||[],d=node('div',null,'indent');
  block.append(node('h2','Executive summary'));
  const counts=SECTIONS.map(g=>[g,papers.filter(p=>p.section===g).length]).filter(([,n])=>n).map(([g,n])=>n+' '+g);
  d.append(node('p',fmtDate(current.date),'summary-date'),node('p',papers.length+' papers · '+counts.join(' · '),'meta'));if(current.provider==='deepseek'){const label=(PROVIDERS[current.model]||'DeepSeek')+(current.coverage?.scope==='legacy-extended'?' · Legacy wider coverage':'');d.append(node('p',label,'meta'));if(Number.isSafeInteger(current.run_id))d.append(extLink('Original workflow run','https://github.com/Hoptune/astro-ph-digest/actions/runs/'+current.run_id,'meta'))}else d.append(node('p',current.provider==='arxiv'?'arXiv · automatic':canonicalLabel(current.date,current),'meta'));
  if(typeof current.summary==='string'&&current.summary.trim())d.append(node('p',current.summary,'summary-text'));
  const highlights=Array.isArray(current.highlights)?current.highlights:[];
  const byId=new Map(papers.map(p=>[pid(p.id),p]));
  const list=node('ul',null,'summary-highlights');
  function paperLink(p,label){
    const a=node('a',label,'highlight-link'),id='paper-'+pid(p.id);
    a.href='#'+encodeURIComponent(id);a.title=p.title;
    a.onclick=event=>{
      if(event.metaKey||event.ctrlKey||event.shiftKey||event.altKey)return;
      if(!document.getElementById(id)){$('search').value='';area='';render()}
      const target=document.getElementById(id);if(!target)return;
      event.preventDefault();history.replaceState(null,'',a.getAttribute('href'));
      target.setAttribute('tabindex','-1');target.focus({preventScroll:true});target.scrollIntoView({block:'start'});
    };
    return a;
  }
  for(const h of highlights){
    const label=typeof h==='string'?h:h?.text;
    if(typeof label!=='string'||!label.trim())continue;
    const linked=[...new Set(Array.isArray(h?.paper_ids)?h.paper_ids.filter(id=>typeof id==='string').map(pid):[])].map(id=>byId.get(id)).filter(Boolean);
    const li=node('li');
    if(linked.length===1)li.append(paperLink(linked[0],label));
    else{
      li.append(document.createTextNode(label));
      if(linked.length){const refs=node('ul',null,'highlight-papers');for(const p of linked){const item=node('li');item.append(paperLink(p,p.title));refs.append(item)}li.append(refs)}
    }
    list.append(li);
  }
  if(list.childElementCount)d.append(node('h3','Key highlights','summary-label'),list);
  block.append(d);s.append(block);
}

function renderCard(p){
  const card=node('article');card.id='paper-'+pid(p.id);
  const h=node('h3');h.append(extLink(p.title,absUrl(p.id)));card.append(h);
  card.append(node('p',authorText(p.authors||[]),'authors'));
  const meta=['arXiv:'+pid(p.id)];if(!area&&p.section)meta.push(p.section);if(p.kind&&p.kind!=='new')meta.push(p.kind);if(likedOnly&&p._date)meta.push(fmtDate(p._date,'short'),p._provider);if(Number.isFinite(p.score))meta.push('relevance '+p.score.toFixed(1)+'/10');if(p.topics?.length)meta.push(p.topics.join(', '));
  const m=node('p',meta.join(' · '),'paper-meta');card.append(m);
  const links=node('p',null,'paper-links');links.append(extLink('arXiv',absUrl(p.id)),extLink('PDF',pdfUrl(p.id)));card.append(links);
  const abstract=node('details',null,'paper-abstract');const original=typeof p.abstract==='string'&&p.abstract.trim();abstract.append(node('summary','Original abstract (arXiv)'));
  if(original){abstract.append(node('p',p.abstract,'abstract-text'));const abstractKey=(p._date||current?.date)+'|'+(p._provider||current?.model||current?.provider||'gpt')+'|'+p.id;abstract.open=expandedAbstracts.has(abstractKey);abstract.addEventListener('toggle',()=>{if(abstract.open)expandedAbstracts.add(abstractKey);else expandedAbstracts.delete(abstractKey)})}
  else abstract.append(node('p','Abstract unavailable in this listing.','muted'),extLink('Read the original abstract on arXiv',absUrl(p.id)));
  card.append(abstract);
  if(typeof p.narrative==='string'&&p.narrative.trim()){const story=node('div',null,'paper-story');for(const paragraph of p.narrative.trim().split(/\n\s*\n/))if(paragraph.trim())story.append(node('p',paragraph.trim()));card.append(story)}
  else{const dl=node('dl',null,'fields');for(const [k,l] of [['summary','Summary'],['methods','Methods'],['findings','Findings'],['limitations','Limitations'],['relevance','Relevance']])if(p[k])dl.append(node('dt',l),node('dd',p[k]));if(dl.childElementCount)card.append(dl)}
  if(typeof p.arxiv_comments==='string'&&p.arxiv_comments.trim())card.append(node('p','Comments: '+p.arxiv_comments,'muted evidence arxiv-comments'));
  if(connected())card.append(buildOwnerActions(p));
  return card;
}
function render(){
  updateAccount();
  const s=$('summary'),out=$('papers');s.replaceChildren();out.replaceChildren();
  if(!current&&!likedOnly){$('section-tabs').replaceChildren();const empty=node('div',null,'archive-empty');empty.setAttribute('role','status');if(!archiveReady||reportLoading){empty.append(node('p','Loading digests…','meta'))}else if(reportLoadFailed){empty.append(node('p','Unable to load the selected digest.','meta'))}else if(archiveUnavailable){empty.append(node('p','Digest archive temporarily unavailable.','meta'))}else{empty.append(node('h2','No digests available yet.'),node('p','New research digests will appear here once published.','meta'))}s.append(empty);return}
  let items=likedOnly?[...cache.values()].sort((a,b)=>{const rank=r=>r.provider==='arxiv'?0:r.provider==='deepseek'?1:r.provider==='antigravity'?3:2;return String(a.date).localeCompare(String(b.date))||rank(a)-rank(b)||(a.run_id||0)-(b.run_id||0)}).flatMap(r=>(r.papers||[]).map(p=>({...p,_date:r.date,_provider:r.provider==='deepseek'?(PROVIDERS[r.model]||'DeepSeek'):r.provider==='arxiv'?'arXiv':canonicalLabel(r.date,r)}))).filter(p=>votes.get(pid(p.id))===1):current.papers||[];
  items=[...new Map(items.map(p=>[pid(p.id),p])).values()];
  renderSummary(s,items);renderPaperMath(s);
  const q=$('search').value.trim().toLowerCase();
  items=items.filter(p=>[p.id,p.title,(p.authors||[]).join(' '),(p.topics||[]).join(' '),p.summary,p.narrative,p.abstract,p.arxiv_comments].join(' ').toLowerCase().includes(q));
  renderTabs(items);
  items=items.filter(p=>!area||p.section===area).sort((a,b)=>(b.score||0)-(a.score||0));
  if(items.length){
    const sec=node('section',null,'group'),title=node('h2',area||'All papers by relevance'),list=node('div',null,'paper-list');title.append(node('span','('+items.length+')','count'));sec.append(title,list);out.append(sec);
    for(const p of items){const card=renderCard(p);list.append(card);renderPaperMath(card)}
  }
  if(!items.length)out.append(node('p',q||area?'No papers match these filters.':'No papers to show.','empty'));
}
async function loadBatched(entries,concurrency=6){
  const queue=entries.slice(),errors=[];
  const workers=Array.from({length:Math.min(concurrency,queue.length)},async()=>{
    while(queue.length){
      const entry=queue.shift();
      try{await getReport(entry)}catch(e){errors.push(e)}
    }
  });
  await Promise.all(workers);
  return errors;
}
document.addEventListener('keydown',e=>{if(!$('report-controls').hidden&&e.key==='/'&&!e.ctrlKey&&!e.metaKey&&!e.altKey&&!/^(INPUT|SELECT|TEXTAREA)$/.test(document.activeElement?.tagName||'')){e.preventDefault();$('search').focus()}});
function updateGenerationSubmit(){
  $('generation-submit').disabled=!connected()||deepseekBusy||deepseekActive||Date.now()<deepseekPendingUntil;
  $('generation-help').textContent='Uses DeepSeek API credit. A successful run replaces the previous report for the same date and model. Only aggregate astro-ph new and cross-listed papers are screened; historical coverage may be limited.';
}
$('generation-model').onchange=updateGenerationSubmit;
function closeGeneration(){
  const panel=$('generation-panel');
  if(panel.open)panel.close();
}
$('generation-toggle').onclick=()=>{
  if(!connected())return;
  const panel=$('generation-panel');
  if(panel.open)return;
  $('generation-date').value=$('date').value||'';
  panel.showModal();
  $('generation-toggle').setAttribute('aria-expanded','true');
  $('generation-date').focus();
  refreshDeepseek();
};
$('generation-close').onclick=closeGeneration;
$('generation-panel').addEventListener('close',()=>{
  $('generation-toggle').setAttribute('aria-expanded','false');
  clearTimeout(deepseekTimer);deepseekTimer=null;
  if(connected())$('generation-toggle').focus();
});
$('generation-panel').addEventListener('click',event=>{
  if(event.target===$('generation-panel'))closeGeneration();
});
$('generation-form').onsubmit=startDeepseek;
$('deepseek-refresh').onclick=refreshDeepseek;
$('account-button').onclick=()=>{if(!connected()){if(authBase())location.assign(authBase()+'/login');return}const out=$('disconnect');out.hidden=!out.hidden;$('account-button').setAttribute('aria-expanded',String(!out.hidden));if(!out.hidden)out.focus()};$('disconnect').onclick=()=>signOut();$('search').oninput=render;$('date').onchange=()=>{likedOnly=false;$('liked').setAttribute('aria-pressed','false');area='';rebuildSelectors($('date').value,$('provider').value==='daily'?'antigravity':$('provider').value);load()};$('provider').onchange=()=>{likedOnly=false;$('liked').setAttribute('aria-pressed','false');area='';load()};$('liked').onclick=async()=>{if(!connected()){status('Connect as owner to view saved likes.');return}likedOnly=!likedOnly;$('liked').setAttribute('aria-pressed',String(likedOnly));if(likedOnly){status('Loading liked papers…');const errors=await loadBatched(dates.flatMap(reportEntries),6);status(errors.length?'Some archive entries could not be loaded: '+errors[0].message:'')}render()};
(async()=>{try{cfg=await json('config.json');updateAccount();const authResult=new URL(location.href).searchParams.get('auth');if(authResult){const clean=new URL(location.href);clean.searchParams.delete('auth');history.replaceState(null,'',clean);if(authResult==='failed')status('GitHub sign-in failed. Check app installation or try again.')}const idx=await json('reports/index.json');gptDates=(idx.dates||[]).filter(validReportDate).sort().reverse();if(idx.providers&&typeof idx.providers==='object')for(const [d,p] of Object.entries(idx.providers))if(validReportDate(d)&&typeof p==='string')canonicalProviders.set(d,p);try{const ag=await json('reports/antigravity/index.json');antigravityDates=(ag.dates||[]).filter(validReportDate).sort().reverse()}catch{}try{dailyDates=(await dailyJSON('index.json')).dates.filter(validReportDate)}catch{status('Automatic feed unavailable. Showing archived reviews.')}
rebuildSelectors([...antigravityDates,...gptDates,...dailyDates].sort().pop(),'antigravity');await load();await refreshArchive();if(!current&&!reportLoading&&!reportLoadFailed&&selectedEntry())await load();await restoreSession()}catch(e){accountChecking=false;archiveReady=true;archiveUnavailable=true;render();status('Could not load portal: '+e.message)}})();