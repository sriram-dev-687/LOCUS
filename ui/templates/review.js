;(()=>{
const form=document.getElementById('follow-up');
const picker=form.querySelector('input'),submit=form.querySelector('button'),status=form.querySelector('[role=status]');

async function investigate(body){
 const response=await fetch('/incidents/stream',{
  method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)
 });
 if(!response.ok){
  const info=await response.json().catch(()=>({}));
  throw Error(typeof info.detail==='string'?info.detail:'Could not start the follow-up. Check the ZIP and refresh this report.');
 }
 const reader=response.body.pipeThrough(new TextDecoderStream()).getReader();
 let pending='';
 while(true){
  const {value,done}=await reader.read();
  const lines=(pending+(value||'')).split('\n');
  // A chunk can end mid-event. Flush the last event even without a trailing newline.
  pending=done?'':lines.pop();
  for(const line of lines){
   if(!line.trim())continue;
   const event=JSON.parse(line);
   if(event.error)throw Error(event.error);
   if(event.stage)status.textContent='Investigating · '+event.stage.replaceAll('_',' ');
   if(event.report==='/reports/'+body.incident_id)return event.report;
  }
  if(done)throw Error('The connection closed. Check Investigations before retrying.');
 }
}

form.onsubmit=async event=>{
 event.preventDefault();
 if(submit.disabled)return;
 const file=picker.files[0];
 if(!file?.size||file.size>10*1024*1024||!file.name.toLowerCase().endsWith('.zip')){
  status.textContent='Choose one nonempty ZIP up to 10 MB.';return;
 }
 submit.disabled=picker.disabled=true;
 status.textContent='Preparing ZIP…';
 try{
  const bytes=new Uint8Array(await file.arrayBuffer());
  let raw='';
  for(let i=0;i<bytes.length;i+=16384)raw+=String.fromCharCode(...bytes.subarray(i,i+16384));
  status.textContent='Starting follow-up…';
  const report=await investigate({
   incident_id:'follow-up.r'+crypto.randomUUID().slice(0,8),
   parent_id:form.dataset.parent,parent_revision:form.dataset.revision,
   files:[{name:file.name,content:btoa(raw)}]
  });
  form.reset();
  location.assign(report);
 }catch(error){
  status.textContent=error instanceof TypeError?'Connection interrupted. Check Investigations before retrying.':error.message;
  submit.disabled=picker.disabled=false;
 }
};
window.addEventListener('pageshow',event=>{
 if(event.persisted){submit.disabled=picker.disabled=false;status.textContent=''}
});
})();
