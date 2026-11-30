'use strict';
const $=id=>document.getElementById(id), node=(tag,text,cls)=>{const n=document.createElement(tag);if(text!=null)n.textContent=text;if(cls)n.className=cls;return n};
let cfg,dates=[],current=null,token='',sessionConnected=false,accountChecking=true,epoch=0,likedOnly=false,votes=new Map(),follows=new Map(),cache=new Map(),busy=false,expandedAbstracts=new Set();
const key=s=>s.normalize('NFKC').trim().toLowerCase().replace(/\s+/g,' ');
const pid=s=>String(s).replace(/v\d+$/,'');
const status=s=>$('status').textContent=s;
async function json(url){const r=await fetch(url,{cache:'no-store'});if(!r.ok)throw Error('HTTP '+r.status);return r.json()}
async function api(path,opts={},credential=token){const r=await fetch('https://api.github.com'+path,{...opts,headers:{Accept:'application/vnd.github+json',Authorization:'Bearer '+credential,'X-GitHub-Api-Version':'2022-11-28',...(opts.body?{'Content-Type':'application/json'}:{})}});if(!r.ok)throw Error('GitHub HTTP '+r.status);return r.json()}
function issue(){return '/repos/'+cfg.feedbackRepo+'/issues/'+cfg.feedbackIssue+'/comments'}
function disconnect(){epoch++;token='';sessionConnected=false;votes.clear();follows.clear();likedOnly=false;$('liked').setAttribute('aria-pressed','false');$('auth').textContent='Not connected.';render()}
function authBase(){if(!cfg?.authBase)return '';try{const u=new URL(cfg.authBase);return u.origin==='https://auth.zwshao.com'&&u.pathname==='/'?u.origin:''}catch{return ''}}
function connected(){return sessionConnected||!!token}
function updateAccount(){const b=$('account-button');if(!b)return;b.disabled=accountChecking;b.dataset.connected=String(connected());b.textContent=accountChecking?'Checking sign-in…':connected()?'✓ Signed in as '+cfg.owner:authBase()?'Sign in with GitHub':'Owner sign-in';b.title=connected()?'Open account settings and sign out':'Sign in to save private feedback';$('github-signin').hidden=!authBase()||connected();$('github-signin-note').hidden=!authBase()||connected()}
async function sessionApi(path,opts={}){const base=authBase();if(!base)throw Error('GitHub sign-in is not configured');const r=await fetch(base+path,{...opts,credentials:'include',cache:'no-store',headers:{...(opts.body?{'Content-Type':'application/json'}:{})}});if(!r.ok){const e=Error('Authentication service HTTP '+r.status);e.status=r.status;throw e}return r.json()}
async function restoreSession(){if(!authBase()){accountChecking=false;updateAccount();return;}const e=epoch;try{const data=await sessionApi('/session');if(e!==epoch)return;if(!data.connected||key(data.login)!==key(cfg.owner))throw Error('Owner session verification failed');token='';sessionConnected=true;votes=new Map(data.votes);follows=new Map(data.follows);$('auth').textContent='Signed in as '+data.login+'. Feedback synchronized.';render()}catch(err){if(e===epoch&&err.status!==401)$('auth').textContent='GitHub sign-in unavailable. You can use the token fallback.'}finally{accountChecking=false;updateAccount()}}
async function signOut(){if(authBase()){try{await sessionApi('/logout',{method:'POST',body:'{}'})}catch{status('Could not end the server session. Try signing out again.');return}}disconnect()}
async function connect(){disconnect();const e=epoch,credential=$('token').value.trim();$('token').value='';if(!credential||!cfg?.feedbackRepo||!cfg?.feedbackIssue)throw Error('Private feedback repository and issue must be configured first.');const repo=await api('/repos/'+cfg.feedbackRepo,{},credential);if(!repo.private)throw Error('Feedback repository must be private.');const user=await api('/user',{},credential);if(key(user.login)!==key(cfg.owner))throw Error('Only the configured owner can submit feedback.');const v=new Map(),f=new Map();for(let page=1;;page++){const cs=await api(issue()+'?per_page=100&page='+page,{},credential);for(const c of cs){if(key(c.user?.login||'')!==key(cfg.owner))continue;try{const x=JSON.parse(c.body);if(x.type==='astro-feedback-v1'&&typeof x.arxiv_id==='string'&&[-1,0,1].includes(x.vote))v.set(pid(x.arxiv_id),x.vote);if(x.type==='astro-follow-v1'&&typeof x.author==='string'&&typeof x.follow==='boolean')f.set(key(x.author),x.follow)}catch{}}if(cs.length<100)break}if(e!==epoch)return;token=credential;votes=v;follows=f;$('auth').textContent='Connected as '+user.login+'. Feedback synchronized.';render()}
async function save(payload,apply){if(!connected()){status('Connect as owner to save feedback.');return}if(busy)return;const e=epoch;busy=true;render();try{if(sessionConnected){await sessionApi('/feedback',{method:'POST',body:JSON.stringify(payload)})}else{await api(issue(),{method:'POST',body:JSON.stringify({body:JSON.stringify({...payload,date:new Date().toISOString()})})})}if(e===epoch){apply();status('Feedback saved privately.')}}catch(err){if(e===epoch){if(sessionConnected&&err.status===401)disconnect();status('Feedback not saved: '+err.message)}}finally{busy=false;render()}}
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
  d.append(node('p',fmtDate(current.date),'summary-date'),node('p',papers.length+' papers · '+counts.join(' · '),'meta'),node('p',current.summary||'','summary-text'),node('small',current.ranking_method||'Initial relevance ranking','method'));
  block.append(d);s.append(block);
  const recs=(current.top_recommendations||[]).map(id=>papers.find(x=>x.id===id)).filter(Boolean);
  if(recs.length){const rb=node('section',null,'block'),ol=node('ol',null,'rec-list'),wrap=node('div',null,'indent');rb.append(node('h2','Recommended reading'));
    for(const item of recs){const li=node('li'),a=node('a',item.title);a.href='#paper-'+pid(item.id);a.onclick=()=>{if(!document.getElementById('paper-'+pid(item.id))){$('search').value='';area='';render()}};
      li.append(a,node('br'),node('span',[item.section,Number.isFinite(item.score)?'relevance '+item.score.toFixed(1)+'/10':''].filter(Boolean).join(' · '),'meta'));ol.append(li)}
    wrap.append(ol);rb.append(wrap);s.append(rb)}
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
$('account-button').onclick=()=>{if(!connected()&&authBase()){location.assign(authBase()+'/login');return}const panel=$('owner-panel');panel.open=true;panel.scrollIntoView({block:'center'});$('auth').focus()};$('connect').onclick=()=>connect().catch(e=>{disconnect();status(e.message)});$('disconnect').onclick=()=>signOut();$('github-signin').onclick=()=>{if(authBase())location.assign(authBase()+'/login')};$('search').oninput=render;$('date').onchange=()=>{likedOnly=false;$('liked').setAttribute('aria-pressed','false');load().catch(e=>status(e.message))};$('liked').onclick=async()=>{if(!connected()){status('Connect as owner to view saved likes.');return}likedOnly=!likedOnly;$('liked').setAttribute('aria-pressed',String(likedOnly));if(likedOnly){try{await Promise.all(dates.map(getReport))}catch(e){status('Some archive entries could not be loaded: '+e.message)}}render()};
(async()=>{try{cfg=await json('config.json');updateAccount();const authResult=new URL(location.href).searchParams.get('auth');if(authResult){const clean=new URL(location.href);clean.searchParams.delete('auth');history.replaceState(null,'',clean);if(authResult==='failed')status('GitHub sign-in failed. Check app installation or try again.')}dates=(await json('reports/index.json')).dates.filter(d=>/^\d{4}-\d{2}-\d{2}$/.test(d)).sort().reverse();for(const d of dates){const o=node('option',fmtDate(d,'short'));o.value=d;$('date').append(o)}const preview='preview-2026-08-10';try{await getReport(preview);dates.push(preview);const o=node('option','10 Aug 2026 · Historical test');o.value=preview;$('date').append(o)}catch(e){status('Historical test unavailable: '+e.message)}await load();await restoreSession()}catch(e){accountChecking=false;updateAccount();status('Could not load portal: '+e.message)}})();