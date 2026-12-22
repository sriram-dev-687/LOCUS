const q=document.getElementById('query'),entries=[...document.querySelectorAll('#ledger details')];
function search(){
 const term=q.value.trim().toLowerCase();
 entries.forEach(e=>e.hidden=!e.textContent.toLowerCase().includes(term));
 document.getElementById('empty').hidden=entries.some(e=>!e.hidden);
}
q.oninput=search;
function reveal(){
 const el=document.getElementById(location.hash.slice(1));
 if(!entries.includes(el))return;
 q.value='';search();el.open=true;el.scrollIntoView({block:'start'});
 el.querySelector('summary').focus({preventScroll:true});
}
window.addEventListener('hashchange',reveal);
document.addEventListener('click',e=>{
 const link=e.target.closest('a[href^="#"]');
 if(link&&link.hash===location.hash)reveal();
});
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
   body.textContent='Run an additional read-only investigation pass for '+incident+' using deeper repository, log, and metric-window checks? The report stays unlocked for review afterward.';
   save.textContent='Run deeper investigation';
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
  notice.textContent=choice==='request_more_investigation'?'Running deeper investigation…':'Saving decision…';
  try{
   const r=await fetch(dialog.dataset.url,{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({choice,revision:dialog.dataset.revision})});
   if(r.ok||r.status===409){location.reload();return}
   notice.textContent='Action could not be saved. Refresh the report and try again.';
  }catch{notice.textContent='Connection interrupted. Refresh to check whether the update completed.'}
  choices.forEach(b=>b.disabled=false);
 };
}


document.getElementById('ask').onsubmit=event=>{
 event.preventDefault();
 const box=document.getElementById('answers');
 const terms=[...new Set(document.getElementById('ask-text').value.toLowerCase().match(/[\p{L}\p{N}_-]{2,}/gu)||[])]
  .filter(t=>!['why','the','how','was','is','what','when','did','which','who','in','to','for','at','from','of','are','and'].includes(t));
 const hits=entries.filter(e=>!e.hasAttribute('data-flagged')).map(e=>{
  const raw=e.querySelector('pre').textContent;
  const lower=raw.toLowerCase();
  const matches=terms.map(t=>lower.indexOf(t)).filter(i=>i>=0);
  const start=Math.max(0,Math.min(...matches)-90);
  return {e,score:matches.length,quote:(start?'…':'')+raw.slice(start,start+320)+(raw.length>start+320?'…':'')};
 }).filter(row=>row.score).sort((a,b)=>b.score-a.score).slice(0,3);
 box.replaceChildren();
 if(!hits.length)box.textContent='Insufficient evidence. Try a component or field name.';
 for(const {e,quote} of hits){
  const source=document.createElement('a'),p=document.createElement('p');
  source.href='#'+e.id;
  source.textContent=e.querySelector('summary span').textContent+' ↗';
  p.textContent=quote;
  box.append(source,p);
 }
};
