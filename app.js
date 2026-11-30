'use strict';
const $=id=>document.getElementById(id), node=(tag,text,cls)=>{const n=document.createElement(tag);if(text!=null)n.textContent=text;if(cls)n.className=cls;return n};
let cfg,dates=[],current=null,token='',epoch=0,likedOnly=false,votes=new Map(),follows=new Map(),cache=new Map(),busy=false,expandedAbstracts=new Set();
const key=s=>s.normalize('NFKC').trim().toLowerCase().replace(/\s+/g,' ');
const pid=s=>String(s).replace(/v\d+$/,'');
const status=s=>$('status').textContent=s;
async function json(url){const r=await fetch(url,{cache:'no-store'});if(!r.ok)throw Error('HTTP '+r.status);return r.json()}
async function api(path,opts={},credential=token){const r=await fetch('https://api.github.com'+path,{...opts,headers:{Accept:'application/vnd.github+json',Authorization:'Bearer '+credential,'X-GitHub-Api-Version':'2022-11-28',...(opts.body?{'Content-Type':'application/json'}:{})}});if(!r.ok)throw Error('GitHub HTTP '+r.status);return r.json()}
function issue(){return '/repos/'+cfg.feedbackRepo+'/issues/'+cfg.feedbackIssue+'/comments'}
function disconnect(){epoch++;token='';votes.clear();follows.clear();likedOnly=false;$('liked').setAttribute('aria-pressed','false');$('auth').textContent='Not connected.';render()}
async function connect(){disconnect();const e=epoch,credential=$('token').value.trim();$('token').value='';if(!credential||!cfg?.feedbackRepo||!cfg?.feedbackIssue)throw Error('Private feedback repository and issue must be configured first.');const repo=await api('/repos/'+cfg.feedbackRepo,{},credential);if(!repo.private)throw Error('Feedback repository must be private.');const user=await api('/user',{},credential);if(key(user.login)!==key(cfg.owner))throw Error('Only the configured owner can submit feedback.');const v=new Map(),f=new Map();for(let page=1;;page++){const cs=await api(issue()+'?per_page=100&page='+page,{},credential);for(const c of cs){if(key(c.user?.login||'')!==key(cfg.owner))continue;try{const x=JSON.parse(c.body);if(x.type==='astro-feedback-v1'&&typeof x.arxiv_id==='string'&&[-1,0,1].includes(x.vote))v.set(pid(x.arxiv_id),x.vote);if(x.type==='astro-follow-v1'&&typeof x.author==='string'&&typeof x.follow==='boolean')f.set(key(x.author),x.follow)}catch{}}if(cs.length<100)break}if(e!==epoch)return;token=credential;votes=v;follows=f;$('auth').textContent='Connected as '+user.login+'. Feedback synchronized.';render()}
async function save(payload,apply){if(!token){status('Connect as owner to save feedback.');return}if(busy)return;const e=epoch;busy=true;render();try{await api(issue(),{method:'POST',body:JSON.stringify({body:JSON.stringify({...payload,date:new Date().toISOString()})})});if(e===epoch){apply();status('Feedback saved privately.')}}catch(err){if(e===epoch)status('Feedback not saved: '+err.message)}finally{busy=false;render()}}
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
const absUrl=id=>'https://arxiv.org/abs/'+encodeURIComponent(pid(id));
const pdfUrl=id=>'https://arxiv.org/pdf/'+encodeURIComponent(pid(id));
function fmtDate(d,style='long'){if(!/^\d{4}-\d{2}-\d{2}$/.test(d||''))return d||'';const t=new Date(d+'T00:00:00Z');return t.toLocaleDateString('en-GB',style==='long'?{weekday:'long',day:'numeric',month:'long',year:'numeric',timeZone:'UTC'}:style==='option'?{day:'numeric',month:'short',year:'numeric',timeZone:'UTC'}:{weekday:'short',day:'numeric',month:'short',year:'numeric',timeZone:'UTC'})}
function extLink(text,href,cls){const a=node('a',text,cls);a.href=href;a.target='_blank';a.rel='noopener noreferrer';return a}
function scoreBadge(score){const b=node('span',score.toFixed(1),'score'+(score>=8.5?' high':score>=7.5?' mid':''));b.append(node('small','/10'));b.title='Relevance score (not a measure of scientific quality)';return b}
function authorLine(authors){const p=node('p',null,'authors');if(!authors.length)return p;const shown=authors.length>AUTHOR_PREVIEW+2?authors.slice(0,AUTHOR_PREVIEW):authors;p.append(shown.join(', '));if(shown.length<authors.length){p.append(' ');p.append(node('span','+ '+(authors.length-shown.length)+' more','more'))}return p}
function renderSummary(s,items){
  if(likedOnly){const lead=node('section',null,'panel lead');lead.append(node('h2','Liked papers'),node('p','Your saved papers across the archive','lead-date'));const st=node('div',null,'lead-stats');st.append(node('span',items.length+' paper'+(items.length===1?'':'s')));lead.append(st);s.append(lead);return}
  const lead=node('section',null,'panel lead');
  lead.append(node('h2','Executive summary'),node('p',fmtDate(current.date),'lead-date'));
  const st=node('div',null,'lead-stats'),papers=current.papers||[];
  const stat=(n,l)=>{const sp=node('span');sp.append(node('b',String(n)),' '+l);return sp};
  st.append(stat(papers.length,'papers'));
  for(const [g,l] of [[SECTIONS[0],'cosmology & galaxies'],[SECTIONS[1],'stellar & abundances'],[SECTIONS[2],'other noteworthy']]){const n=papers.filter(p=>p.section===g).length;if(n)st.append(stat(n,l))}
  lead.append(st,node('p',current.summary||'','lead-text'),node('small',current.ranking_method||'Initial relevance ranking','method'));
  s.append(lead);
  const recs=(current.top_recommendations||[]).map(id=>papers.find(x=>x.id===id)).filter(Boolean);
  if(recs.length){const panel=node('section',null,'panel recs'),ol=node('ol',null,'rec-list');panel.append(node('h2','Recommended reading'));
    for(const item of recs){const li=node('li'),a=node('a',item.title);a.href='#paper-'+pid(item.id);a.onclick=()=>{if(!document.getElementById('paper-'+pid(item.id))){$('search').value='';$('section').value='';render()}};li.append(a,node('small',[item.section,Number.isFinite(item.score)?item.score.toFixed(1)+'/10':''].filter(Boolean).join(' · '),'muted'));ol.append(li)}
    panel.append(ol);s.append(panel)}
}
function renderCard(p){
  const card=node('article','','paper');card.id='paper-'+pid(p.id);
  const head=node('div',null,'paper-head'),h=node('h3');h.append(extLink(p.title,absUrl(p.id)));head.append(h);
  if(Number.isFinite(p.score))head.append(scoreBadge(p.score));
  const meta=node('div',null,'paper-meta');meta.append(node('span','arXiv:'+pid(p.id),'paper-id'));
  if(p.kind&&p.kind!=='new')meta.append(node('span',p.kind,'tag'));
  if(likedOnly&&p._date)meta.append(node('span',fmtDate(p._date,'short')));
  meta.append(extLink('Abstract ↗',absUrl(p.id)),extLink('PDF ↗',pdfUrl(p.id)));
  card.append(head,meta,authorLine(p.authors||[]));
  if(p.topics?.length){const ul=node('ul',null,'topics');for(const t of p.topics)ul.append(node('li',t));card.append(ul)}
  if(typeof p.narrative==='string'&&p.narrative.trim()){const story=node('div',null,'paper-story');for(const paragraph of p.narrative.trim().split(/\n\s*\n/))if(paragraph.trim())story.append(node('p',paragraph.trim()));if(p.evidence_level)story.append(node('small',p.evidence_level,'muted evidence'));card.append(story)}
  else{const dl=node('dl',null,'fields');for(const [k,l] of [['summary','Summary'],['methods','Methods'],['findings','Findings'],['limitations','Limitations'],['relevance','Relevance']])if(p[k])dl.append(node('dt',l),node('dd',p[k]));if(dl.childElementCount)card.append(dl)}
  const abstract=node('details',null,'paper-abstract');const original=typeof p.abstract==='string'&&p.abstract.trim();abstract.append(node('summary','Original abstract (arXiv)'));
  if(original){abstract.append(node('p',p.abstract,'abstract-text'));const abstractKey=(p._date||current.date)+'|'+p.id;abstract.open=expandedAbstracts.has(abstractKey);abstract.addEventListener('toggle',()=>{if(abstract.open)expandedAbstracts.add(abstractKey);else expandedAbstracts.delete(abstractKey)})}
  else abstract.append(node('p','Original text is not stored in this older report.','muted'),extLink('Read the original abstract on arXiv',absUrl(p.id)));
  card.append(abstract);
  if(token){const actions=node('div',null,'owner-actions'),v=votes.get(pid(p.id));
    const up=button('👍 Like',v===1,()=>vote(p,1)),down=button('👎 Dislike',v===-1,()=>vote(p,-1));up.classList.add('vote-up');down.classList.add('vote-down');actions.append(up,down);
    const authors=node('details',null,'follow');authors.append(node('summary','Follow or unfollow authors'));const names=node('div',null,'actions');
    for(const name of p.authors||[]){const b=button((follows.get(key(name))?'✓ ':'+ ')+name,!!follows.get(key(name)),()=>follow(name));b.className='author';names.append(b)}
    authors.append(names);actions.append(authors);card.append(actions)}
  return card;
}
function render(){
  const s=$('summary'),out=$('papers');s.replaceChildren();out.replaceChildren();
  if(!current){s.append(node('p','No daily reports published yet.','empty'));return}
  let items=likedOnly?[...cache.entries()].flatMap(([d,r])=>(r.papers||[]).map(p=>({...p,_date:r.date||d}))).filter(p=>votes.get(pid(p.id))===1):current.papers||[];
  items=[...new Map(items.map(p=>[pid(p.id),p])).values()];
  renderSummary(s,items);renderPaperMath(s);
  const q=$('search').value.trim().toLowerCase(),section=$('section').value;
  items=items.filter(p=>(!section||p.section===section)&&[p.id,p.title,(p.authors||[]).join(' '),(p.topics||[]).join(' '),p.summary,p.narrative,p.abstract].join(' ').toLowerCase().includes(q)).sort((a,b)=>(b.score||0)-(a.score||0));
  for(const group of SECTIONS){const groupItems=items.filter(p=>p.section===group);if(!groupItems.length)continue;
    const sec=node('section',null,'group'),title=node('h2',group,'group-title');title.append(node('span',String(groupItems.length),'count'));sec.append(title);out.append(sec);
    for(const p of groupItems){const card=renderCard(p);sec.append(card);renderPaperMath(card)}}
  if(!items.length)out.append(node('p',q||section?'No papers match these filters.':'No papers to show.','empty'));
}
document.addEventListener('keydown',e=>{if(e.key==='/'&&!e.ctrlKey&&!e.metaKey&&!e.altKey&&!/^(INPUT|SELECT|TEXTAREA)$/.test(document.activeElement?.tagName||'')){e.preventDefault();$('search').focus()}});
$('connect').onclick=()=>connect().catch(e=>{disconnect();status(e.message)});$('disconnect').onclick=disconnect;$('search').oninput=render;$('section').onchange=render;$('date').onchange=()=>{likedOnly=false;$('liked').setAttribute('aria-pressed','false');load().catch(e=>status(e.message))};$('liked').onclick=async()=>{if(!token){status('Connect as owner to view saved likes.');return}likedOnly=!likedOnly;$('liked').setAttribute('aria-pressed',String(likedOnly));if(likedOnly){try{await Promise.all(dates.map(getReport))}catch(e){status('Some archive entries could not be loaded: '+e.message)}}render()};
(async()=>{try{cfg=await json('config.json');dates=(await json('reports/index.json')).dates.filter(d=>/^\d{4}-\d{2}-\d{2}$/.test(d)).sort().reverse();for(const d of dates){const o=node('option',fmtDate(d,'option'));o.value=d;$('date').append(o)}const preview='preview-2026-08-10';try{await getReport(preview);dates.push(preview);const o=node('option','10 Aug 2026 · Historical test');o.value=preview;$('date').append(o)}catch(e){status('Historical test unavailable: '+e.message)}await load()}catch(e){status('Could not load portal: '+e.message)}})();