'use strict';
const $=id=>document.getElementById(id), node=(tag,text,cls)=>{const n=document.createElement(tag);if(text!=null)n.textContent=text;if(cls)n.className=cls;return n};
let cfg,dates=[],current=null,sessionConnected=false,accountChecking=true,epoch=0,likedOnly=false,votes=new Map(),follows=new Map(),cache=new Map(),busy=false,expandedAbstracts=new Set();
const key=s=>s.normalize('NFKC').trim().toLowerCase().replace(/\s+/g,' ');
const pid=s=>String(s).replace(/v\d+$/,'');
const status=s=>$('status').textContent=s;
async function json(url){const r=await fetch(url,{cache:'no-store'});if(!r.ok)throw Error('HTTP '+r.status);return r.json()}
function disconnect(){epoch++;sessionConnected=false;votes.clear();follows.clear();likedOnly=false;$('liked').setAttribute('aria-pressed','false');render()}
function authBase(){if(!cfg?.authBase)return '';try{const u=new URL(cfg.authBase);return u.origin==='https://auth.zwshao.com'&&u.pathname==='/'?u.origin:''}catch{return ''}}
function connected(){return sessionConnected}
function updateAccount(){const b=$('account-button'),out=$('disconnect');if(!b)return;b.disabled=accountChecking||busy||!authBase();b.dataset.connected=String(connected());b.textContent=accountChecking?'Checking sign-in…':connected()?'✓ Signed in as '+cfg.owner:authBase()?'Sign in with GitHub':'Sign-in unavailable';b.title=connected()?'Show sign-out option':'Sign in to save private feedback';if(!connected()){out.hidden=true;b.setAttribute('aria-expanded','false')}out.disabled=busy||accountChecking;updateDeepseek()}
async function sessionApi(path,opts={}){const base=authBase();if(!base)throw Error('GitHub sign-in is not configured');const r=await fetch(base+path,{...opts,credentials:'include',cache:'no-store',headers:{...(opts.body?{'Content-Type':'application/json'}:{})}});if(!r.ok){let message='Authentication service HTTP '+r.status;try{const data=await r.json();if(typeof data.error==='string')message=data.error}catch{}const e=Error(message);e.status=r.status;throw e}return r.json()}

let deepseekBusy=false,deepseekTimer=null,deepseekPendingUntil=0,deepseekActive=false;
function updateDeepseek(){
  const panel=$('deepseek-panel');if(!panel)return;
  panel.hidden=!connected();
  $('deepseek-toggle').hidden=!connected();
  if(!connected()){panel.open=false;clearTimeout(deepseekTimer);deepseekTimer=null;deepseekPendingUntil=0;deepseekActive=false;$('deepseek-runs').replaceChildren();$('deepseek-status').textContent='';$('deepseek-result').hidden=true}
  $('deepseek-submit').disabled=deepseekBusy||deepseekActive||Date.now()<deepseekPendingUntil;
}
function deepseekError(e){if(e.status===401){disconnect();status('Please sign in again.');return} $('deepseek-status').textContent=e.message}
async function refreshDeepseek(){
  clearTimeout(deepseekTimer);deepseekTimer=null;
  if(!connected()||!$('deepseek-panel').open)return;
  const e=epoch;
  try{
    const result=await sessionApi('/deepseek/runs');
    if(e!==epoch||!connected())return;
    const runs=Array.isArray(result.runs)?result.runs:[];
    deepseekActive=runs.some(r=>r.status!=='completed');
    const list=$('deepseek-runs');list.replaceChildren();
    for(const run of runs){
      if(!Number.isSafeInteger(run.id)||run.id<=0)continue;
      const li=node('li'),a=node('a',run.title||'DeepSeek alternative');a.href='https://github.com/Hoptune/astro-ph-digest/actions/runs/'+run.id;a.target='_blank';a.rel='noopener noreferrer';
      const label=run.status==='completed'?(run.conclusion==='success'?'Completed · View result':run.conclusion||'Completed'):(run.status==='in_progress'?'Running':run.status==='queued'?'Queued':run.status);
      li.append(a,node('span',' · '+label,'muted'));list.append(li);
    }
    if(!runs.length)list.append(node('li','No recent DeepSeek runs.','muted'));
    if(deepseekActive||Date.now()<deepseekPendingUntil)deepseekTimer=setTimeout(refreshDeepseek,10000);
  }catch(err){if(e===epoch&&connected())deepseekError(err)}
  finally{if(e===epoch)updateDeepseek()}
}
async function startDeepseek(event){
  event.preventDefault();
  if(!connected()||deepseekBusy||deepseekActive||Date.now()<deepseekPendingUntil)return;
  const date=$('deepseek-date').value,model=$('deepseek-model').value,scope=$('deepseek-scope').value,e=epoch;
  if(!date||!['deepseek-flash','deepseek-v4-pro'].includes(model)||!['new','standard','extended'].includes(scope))return;
  deepseekBusy=true;deepseekPendingUntil=Date.now()+60000;updateDeepseek();
  $('deepseek-status').textContent='Submitting request…';$('deepseek-result').hidden=true;
  try{
    const data=await sessionApi('/deepseek/dispatch',{method:'POST',body:JSON.stringify({date,model,scope})});
    if(e!==epoch||!connected())return;
    if(!data.accepted)throw Error('GitHub did not confirm acceptance. Check recent runs before retrying.');
    $('deepseek-status').textContent='Request accepted by GitHub. The GPT archive is unchanged.';
    const a=$('deepseek-result');a.href=Number.isSafeInteger(data.id)&&data.id>0?'https://github.com/Hoptune/astro-ph-digest/actions/runs/'+data.id:'https://github.com/Hoptune/astro-ph-digest/actions/workflows/deepseek-alternative.yml';a.hidden=false;
  }catch(err){if(e===epoch&&connected())deepseekError(err)}
  finally{if(e===epoch){deepseekBusy=false;updateDeepseek();refreshDeepseek()}else deepseekBusy=false}
}

async function restoreSession(){if(!authBase()){accountChecking=false;updateAccount();return;}const e=epoch;try{const data=await sessionApi('/session');if(e!==epoch)return;if(!data.connected||key(data.login)!==key(cfg.owner))throw Error('Owner session verification failed');sessionConnected=true;votes=new Map(data.votes);follows=new Map(data.follows);render()}catch(err){if(e===epoch&&err.status!==401)status('GitHub sign-in unavailable. Please try again.')}finally{accountChecking=false;updateAccount()}}
async function signOut(){if(busy||!connected())return;busy=true;updateAccount();try{await sessionApi('/logout',{method:'POST',body:'{}'});disconnect();status('Signed out.')}catch{status('Could not end the server session. Try signing out again.')}finally{busy=false;render()}}
async function save(payload,apply){if(!connected()){status('Sign in to save feedback.');return}if(busy)return;const e=epoch;busy=true;render();try{await sessionApi('/feedback',{method:'POST',body:JSON.stringify(payload)});if(e===epoch){apply();status('Feedback saved privately.')}}catch(err){if(e===epoch){if(err.status===401)disconnect();status('Feedback not saved: '+err.message)}}finally{busy=false;render()}}
function vote(p,v){const id=pid(p.id),next=votes.get(id)===v?0:v;save({type:'astro-feedback-v1',arxiv_id:id,vote:next},()=>votes.set(id,next))}
function follow(a){const id=key(a),next=!follows.get(id);save({type:'astro-follow-v1',author:a,follow:next},()=>follows.set(id,next))}
async function getReport(d){if(!cache.has(d))cache.set(d,await json('reports/'+encodeURIComponent(d)+'.json'));return cache.get(d)}
async function load(){const d=$('date').value;if(!d){current=null;render();return}const r=await getReport(d);if($('date').value===d){current=r;render()}}
function button(text,active,fn){const b=node('button',text);b.setAttribute('aria-pressed',String(active));b.disabled=busy;b.onclick=fn;return b}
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
  d.append(node('p',fmtDate(current.date),'summary-date'),node('p',papers.length+' papers · '+counts.join(' · '),'meta'));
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
  const meta=['arXiv:'+pid(p.id)];if(!area&&p.section)meta.push(p.section);if(p.kind&&p.kind!=='new')meta.push(p.kind);if(likedOnly&&p._date)meta.push(fmtDate(p._date,'short'));if(Number.isFinite(p.score))meta.push('relevance '+p.score.toFixed(1)+'/10');if(p.topics?.length)meta.push(p.topics.join(', '));
  const m=node('p',meta.join(' · '),'paper-meta');card.append(m);
  const links=node('p',null,'paper-links');links.append(extLink('arXiv',absUrl(p.id)),extLink('PDF',pdfUrl(p.id)));card.append(links);
  if(typeof p.narrative==='string'&&p.narrative.trim()){const story=node('div',null,'paper-story');for(const paragraph of p.narrative.trim().split(/\n\s*\n/))if(paragraph.trim())story.append(node('p',paragraph.trim()));if(p.evidence_level)story.append(node('p',p.evidence_level,'muted evidence'));card.append(story)}
  else{const dl=node('dl',null,'fields');for(const [k,l] of [['summary','Summary'],['methods','Methods'],['findings','Findings'],['limitations','Limitations'],['relevance','Relevance']])if(p[k])dl.append(node('dt',l),node('dd',p[k]));if(dl.childElementCount)card.append(dl)}
  const abstract=node('details',null,'paper-abstract');const original=typeof p.abstract==='string'&&p.abstract.trim();abstract.append(node('summary','Original abstract (arXiv)'));
  if(original){abstract.append(node('p',p.abstract,'abstract-text'));const abstractKey=(p._date||current.date)+'|'+p.id;abstract.open=expandedAbstracts.has(abstractKey);abstract.addEventListener('toggle',()=>{if(abstract.open)expandedAbstracts.add(abstractKey);else expandedAbstracts.delete(abstractKey)})}
  else abstract.append(node('p','Original text is not stored in this older report.','muted'),extLink('Read the original abstract on arXiv',absUrl(p.id)));
  card.append(abstract);
  if(connected()){const actions=node('div',null,'owner-actions'),v=votes.get(pid(p.id));
    const up=button('Like',v===1,()=>vote(p,1)),down=button('Dislike',v===-1,()=>vote(p,-1));up.className=down.className='tab';actions.append(up,down);
    const authors=node('details',null,'follow');authors.append(node('summary','Follow or unfollow authors'));const names=node('div',null,'actions');
    for(const name of p.authors||[]){const b=button((follows.get(key(name))?'✓ ':'+ ')+name,!!follows.get(key(name)),()=>follow(name));b.className='tab author';names.append(b)}
    authors.append(names);actions.append(authors);card.append(actions)}
  return card;
}
function render(){
  updateAccount();
  const s=$('summary'),out=$('papers');s.replaceChildren();out.replaceChildren();
  if(!current){$('section-tabs').replaceChildren();s.append(node('p','No daily reports published yet.','empty'));return}
  let items=likedOnly?[...cache.entries()].flatMap(([d,r])=>(r.papers||[]).map(p=>({...p,_date:r.date||d}))).filter(p=>votes.get(pid(p.id))===1):current.papers||[];
  items=[...new Map(items.map(p=>[pid(p.id),p])).values()];
  renderSummary(s,items);renderPaperMath(s);
  const q=$('search').value.trim().toLowerCase();
  items=items.filter(p=>[p.id,p.title,(p.authors||[]).join(' '),(p.topics||[]).join(' '),p.summary,p.narrative,p.abstract].join(' ').toLowerCase().includes(q));
  renderTabs(items);
  items=items.filter(p=>!area||p.section===area).sort((a,b)=>(b.score||0)-(a.score||0));
  if(items.length){
    const sec=node('section',null,'group'),title=node('h2',area||'All papers by relevance'),list=node('div',null,'paper-list');title.append(node('span','('+items.length+')','count'));sec.append(title,list);out.append(sec);
    for(const p of items){const card=renderCard(p);list.append(card);renderPaperMath(card)}
  }
  if(!items.length)out.append(node('p',q||area?'No papers match these filters.':'No papers to show.','empty'));
}
document.addEventListener('keydown',e=>{if(e.key==='/'&&!e.ctrlKey&&!e.metaKey&&!e.altKey&&!/^(INPUT|SELECT|TEXTAREA)$/.test(document.activeElement?.tagName||'')){e.preventDefault();$('search').focus()}});
$('deepseek-toggle').onclick=()=>{if(!connected())return;const panel=$('deepseek-panel');panel.open=!panel.open;panel.hidden=false;$('deepseek-toggle').setAttribute('aria-expanded',String(panel.open));if(panel.open){if(!$('deepseek-date').value)$('deepseek-date').value=$('date').value||'';refreshDeepseek();$('deepseek-date').focus()}else{clearTimeout(deepseekTimer);deepseekTimer=null}};$('deepseek-form').onsubmit=startDeepseek;$('deepseek-refresh').onclick=refreshDeepseek;$('account-button').onclick=()=>{if(!connected()){if(authBase())location.assign(authBase()+'/login');return}const out=$('disconnect');out.hidden=!out.hidden;$('account-button').setAttribute('aria-expanded',String(!out.hidden));if(!out.hidden)out.focus()};$('disconnect').onclick=()=>signOut();$('search').oninput=render;$('date').onchange=()=>{likedOnly=false;$('liked').setAttribute('aria-pressed','false');load().catch(e=>status(e.message))};$('liked').onclick=async()=>{if(!connected()){status('Connect as owner to view saved likes.');return}likedOnly=!likedOnly;$('liked').setAttribute('aria-pressed',String(likedOnly));if(likedOnly){try{await Promise.all(dates.map(getReport))}catch(e){status('Some archive entries could not be loaded: '+e.message)}}render()};
(async()=>{try{cfg=await json('config.json');updateAccount();const authResult=new URL(location.href).searchParams.get('auth');if(authResult){const clean=new URL(location.href);clean.searchParams.delete('auth');history.replaceState(null,'',clean);if(authResult==='failed')status('GitHub sign-in failed. Check app installation or try again.')}dates=(await json('reports/index.json')).dates.filter(d=>/^\d{4}-\d{2}-\d{2}$/.test(d)).sort().reverse();for(const d of dates){const o=node('option',fmtDate(d,'short'));o.value=d;$('date').append(o)}await load();await restoreSession()}catch(e){accountChecking=false;updateAccount();status('Could not load portal: '+e.message)}})();