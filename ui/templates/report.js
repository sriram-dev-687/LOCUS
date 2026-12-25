;(()=>{
const q=document.getElementById('query'),records=document.getElementById('records');
let entries=[...records.querySelectorAll('.record')];
const archive=JSON.parse(document.getElementById('archive')?.textContent||'[]');
const template=entries[0],pageSize=100,byId=new Map();
let page=0,results=[];
archive.forEach((r,i)=>{
 r.number=String(i+1).padStart(2,'0');
 byId.set(r.id,r);
});
function makeRecord(r){
 const el=template.cloneNode(true);
 el.id=r.id;
 el.toggleAttribute('data-key',r.key);
 el.toggleAttribute('data-flagged',r.flagged);
 el.querySelector('code').textContent=r.number;
 el.querySelector('small').textContent=r.label+(r.time?' · '+r.time:'');
 el.querySelector('b').textContent=r.title;
 el.querySelector('p').textContent=r.reason;
 el.querySelector('blockquote')?.remove();
 if(r.quote){
  const quote=document.createElement('blockquote');
  quote.textContent=r.quote;el.querySelector('p').after(quote);
 }
 el.querySelector('.locator').textContent=r.locator;
 const original=el.querySelector('.original'),link=original.querySelector('a');
 const pre=original.querySelector('pre');
 pre.textContent=r.raw;
 original.replaceChildren(original.querySelector('summary'),r.source+' · '+r.id,pre,
  'Retrieved '+r.retrieved,document.createElement('br'),'SHA-256 · '+r.hash);
 if(link){link.href=link.getAttribute('href').replace(/[^/]+$/,r.id);original.append(link)}
 return el;
}
function showPage(n){
 page=n;
 const start=page*pageSize;
 entries=results.slice(start,start+pageSize).map(makeRecord);
 records.replaceChildren(...entries);
 document.getElementById('prev-page').disabled=page===0;
 document.getElementById('next-page').disabled=start+pageSize>=results.length;
 document.getElementById('page-status').textContent=results.length?`${start+1}–${start+entries.length} of ${results.length}`:'0 records';
 document.getElementById('empty').hidden=!!results.length;
}
if(archive.length){
 results=archive;showPage(0);
 document.getElementById('prev-page').onclick=()=>showPage(page-1);
 document.getElementById('next-page').onclick=()=>showPage(page+1);
}
const filters=[...document.querySelectorAll('[data-filter]')],peek=document.getElementById('peek');
let filter='all';
function setFilter(name){
 filter=name;
 filters.forEach(button=>button.setAttribute('aria-pressed',String(button.dataset.filter===filter)));
 search();
}
filters.forEach(button=>button.onclick=()=>setFilter(button.dataset.filter));
function search(){
 const term=q.value.trim().toLowerCase();
 if(archive.length){
  results=archive.filter(r=>(filter==='all'||r[filter])&&(!term||
   [r.id,r.number,r.locator,r.title,r.label,r.time,r.quote,r.reason,r.raw,r.hash,r.source].some(v=>v?.toLowerCase().includes(term))));
  showPage(0);return;
 }
 entries.forEach(e=>e.hidden=(filter!=='all'&&!e.hasAttribute('data-'+filter))||(term!==''&&!e.textContent.toLowerCase().includes(term)));
 document.getElementById('empty').hidden=entries.some(e=>!e.hidden);
}
q.oninput=search;
function reveal(){
 const id=location.hash.slice(1),item=byId.get(id);
 if(item){
  q.value='';setFilter('all');showPage(Math.floor((Number(item.number)-1)/pageSize));
 }
 const el=document.getElementById(id);
 if(!entries.includes(el))return;
 if(!item){q.value='';setFilter('all')}
 el.open=true;el.scrollIntoView({block:'start'});
 el.querySelector('summary').focus({preventScroll:true});
}
window.addEventListener('hashchange',reveal);
document.addEventListener('click',e=>{
 const link=e.target.closest('a[href^="#"]');
 if(!link||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey)return;
 const id=link.hash.slice(1);
 const record=document.getElementById(id) || (byId.has(id)?makeRecord(byId.get(id)):null);
 if(!record?.classList.contains('record'))return;
 if(link.id==='go-record'||!peek.showModal){
  if(peek.open)peek.close();
  if(link.hash===location.hash)reveal();
  return;
 }
 e.preventDefault();
 document.getElementById('peek-label').textContent='Evidence '+record.querySelector('code').textContent+' · '+record.querySelector('small').textContent;
 document.getElementById('peek-title').textContent=record.querySelector('b').textContent;
 const content=record.querySelector('.inside').cloneNode(true);
 content.querySelector('details').open=false;
 document.getElementById('peek-content').replaceChildren(content);
 document.getElementById('go-record').setAttribute('href',link.hash);
 peek.showModal();
 peek.scrollTop=0;
});
peek.querySelector('.close').onclick=()=>peek.close();
peek.addEventListener('close',()=>document.getElementById('peek-content').replaceChildren());
reveal();
let collapsed=[];
window.addEventListener('beforeprint',()=>{
 collapsed=[...document.querySelectorAll('details:not([open])')];
 collapsed.forEach(d=>d.open=true);entries.forEach(e=>e.hidden=false);
});
window.addEventListener('afterprint',()=>{collapsed.forEach(d=>d.open=false);search()});
document.getElementById('print').onclick=()=>window.print();
const dialog=document.getElementById('confirm');
if(dialog){
 const save=document.getElementById('save'),notice=document.getElementById('notice'),body=document.getElementById('confirm-body');
 const choices=[...document.querySelectorAll('[data-choice]')];
 const incident=document.querySelector('.crumb span')?.textContent||'this incident';
 let choice;
 choices.forEach(button=>button.onclick=()=>{
  choice=button.dataset.choice;
  document.getElementById('question').textContent=button.textContent.trim()+'?';
  if(choice==='request_more_investigation'){
   body.textContent='If the bundle is mounted, this runs deeper read-only checks and opens a new revision for review. For an upload, this records the request and locks this report. Upload a full ZIP afterward to start a linked follow-up.';
   save.textContent='Request investigation';
  }else{
   const strong=document.createElement('strong');
   strong.textContent=incident;
   body.replaceChildren('This saves a single decision for ',strong,' and locks this report. No fix or further investigation will run automatically.');
   save.textContent='Record decision';
  }
  dialog.showModal();
 });
 document.getElementById('cancel').onclick=()=>dialog.close();
 save.onclick=async()=>{
  dialog.close();choices.forEach(b=>b.disabled=true);
  notice.textContent=choice==='request_more_investigation'?'Processing investigation request…':'Saving decision…';
  const reviewer=document.getElementById('reviewer').value.trim();
  const comment=document.getElementById('comment').value.trim();
  try{
   const r=await fetch(dialog.dataset.url,{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({choice,revision:dialog.dataset.revision,reviewer:reviewer||undefined,comment:comment||undefined})});
   if(r.ok){location.reload();return}
   notice.textContent=r.status===409?'The report changed or is busy. Refresh before reviewing again.':'Action could not be saved. Check your entries and try again.';
  }catch{notice.textContent='Connection interrupted. Refresh to check whether the update completed.'}
  choices.forEach(b=>b.disabled=false);
 };
}


document.getElementById('ask').onsubmit=event=>{
 event.preventDefault();
 const box=document.getElementById('answers');
 const terms=[...new Set(document.getElementById('ask-text').value.toLowerCase().match(/[\p{L}\p{N}_-]{2,}/gu)||[])]
  .filter(t=>!['why','the','how','was','is','what','when','did','which','who','in','to','for','at','from','of','are','and'].includes(t))
  .map(t=>({changed:'change',field:'format',late:'delay',failure:'fail'})[t]||t);
 const rows=archive.length?archive:entries.filter(e=>!e.hasAttribute('data-flagged')).map(e=>{
  const title=e.querySelector('summary b').textContent;
  const quote=e.querySelector('blockquote')?.textContent||e.querySelector('.inside p').textContent;
  return {id:e.id,number:e.querySelector('summary code').textContent,title,quote,raw:e.querySelector('pre').textContent};
 });
 const hits=rows.filter(r=>!r.flagged).map(e=>{
  const title=e.title,quote=e.quote||e.reason;
  const lower=(title+' '+quote).toLowerCase(),raw=e.raw.toLowerCase();
  const score=terms.reduce((n,t)=>n+(lower.includes(t)?2:raw.includes(t)?1:0),0);
  return {e,score,title,quote};
 }).filter(row=>row.score).sort((a,b)=>b.score-a.score).slice(0,3);
 box.replaceChildren();
 if(!hits.length)box.textContent='Insufficient evidence. Try a component or field name.';
 for(const {e,title,quote} of hits){
  const source=document.createElement('a'),p=document.createElement('p');
  source.href='#'+e.id;
  source.textContent=e.number+' · '+title+' ↗';
  p.textContent=quote;
  box.append(source,p);
 }
};
})();
