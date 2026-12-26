(()=>{
 const dialog=$('launcher'),run=$('run'),chip=$('run-chip'),drop=$('drop-area');
 const sources=[...dialog.querySelectorAll('[data-source]')];
 const phases=[...dialog.querySelectorAll('[data-stage]')];
 let source='upload',files=[],uploadName='',busy=false,report='',reading=false;

 const limit=10*1024*1024;
 const message=text=>{$('note').textContent=text};
 const chipText=text=>{chip.querySelector('span').textContent=text};
 function show(){
  play(false);
  dialog.showModal();
  const status=$('model-status');
  status.textContent='Checking model…';
  fetch('/model/status',{cache:'no-store'}).then(r=>r.json()).then(info=>{
    const label=info.provider+' · '+info.model;
    status.textContent=info.ready===null?label+' · Checked at run time':info.ready?label:info.model+' unavailable';
    status.parentElement.classList.toggle('offline',info.ready===false);
  }).catch(()=>{status.textContent='Model status unavailable'});
  chip.hidden=true;
 }
 document.querySelectorAll('[data-start]').forEach(button=>button.onclick=show);
 dialog.querySelector('.close').onclick=$('minimize').onclick=()=>dialog.close();
 dialog.addEventListener('click',e=>{
  if(e.target!==dialog)return;
  const r=dialog.getBoundingClientRect();
  if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)dialog.close();
 });
 dialog.addEventListener('close',()=>{chip.hidden=!(busy||report)});
 chip.onclick=()=>report?location.assign(report):show();

 function update(){
  const ready=source==='mounted'?$('bundle'):source==='upload'?files.length:$('alert-text').value.trim();
  run.disabled=busy||reading||!ready;
 }
 function switchSource(value){
  source=value;
  for(const button of sources){
   const selected=button.dataset.source===value;
   button.setAttribute('aria-pressed',String(selected));
   $(button.getAttribute('aria-controls')).hidden=!selected;
  }
  $('data-policy').textContent=value==='mounted'?'No changes will be applied.':'Temporary files are removed after processing. The masked report is saved.';
  message('');update();
 }
 sources.forEach(button=>button.onclick=()=>switchSource(button.dataset.source));
 $('alert-text').oninput=()=>{message('');update()};
 $('example').onclick=()=>{
  $('alert-text').value=JSON.stringify({component:'shipments',category:'freshness',status:'firing',delay_minutes:48,upstream:['normalize']},null,2);
  $('alert-text').oninput();
  $('alert-text').focus();
 };
 const size=n=>n<1024?n+' B':n<1048576?(n/1024).toFixed(1)+' KB':(n/1048576).toFixed(1)+' MB';
 function reset(){
  files=[];uploadName='';
  $('local-files').value=$('local-folder').value='';
  $('manifest').hidden=true;drop.hidden=false;
  $('file-list').replaceChildren();
  message('');update();
 }
 $('reset-files').onclick=reset;
 $('browse').onclick=()=>$('local-files').click();
 $('browse-folder').onclick=()=>$('local-folder').click();

 // A directory picker includes the outer folder. Send only bundle-relative names.
 function accept(entries,folder=''){
  reset();
  if(!entries.length)return;
  const bytes=entries.reduce((n,item)=>n+item.file.size,0);
  if(entries.length>64||bytes>limit)throw Error('Choose up to 64 files and 10 MB total.');
  const names=new Set();
  for(const item of entries){
   if(!/\.(json|jsonl|ndjson|tsv|csv|log|txt|md|yaml|yml|zip)$/i.test(item.name)&&!/^repo\/.+\.(py|sql|java|diff|patch)$/i.test(item.name))
    throw Error('Unsupported file '+item.name+'. Choose text evidence or a ZIP.');
   if(/\.zip$/i.test(item.name)&&entries.length!==1)throw Error('Choose one ZIP at a time.');
   if(names.has(item.name.toLowerCase()))throw Error('Multiple files have the same name. Choose one bundle.');
   names.add(item.name.toLowerCase());
  }

  files=entries;
  const original=files[0].file.name;
  uploadName=folder||(/^alert\.json$/i.test(original)?'':original.replace(/\.[^.]+$/,''));
  $('file-count').textContent=files.length+(files.length===1?' file':' files')+' · '+size(bytes);
  for(const {file,name} of files){
   const li=document.createElement('li'),small=document.createElement('small');
   li.append(document.createTextNode(name));
   small.textContent=size(file.size);
   li.append(small);$('file-list').append(li);
  }
  drop.hidden=true;$('manifest').hidden=false;update();
 }
 for(const input of [$('local-files'),$('local-folder')]){
  input.onchange=()=>{
   if(!input.files.length)return;
   const folder=input===$('local-folder')?input.files[0].webkitRelativePath.split('/')[0]:'';
   try{accept(Array.from(input.files,file=>({file,name:file.webkitRelativePath?.split('/').slice(1).join('/')||file.name})),folder)}
   catch(e){message(e.message)}
  };
 }
 async function walk(entry,path,items){
  if(items.length>=64||path.split('/').length>8)throw Error('Choose a smaller incident folder.');
  if(entry.isFile){
   const file=await new Promise((ok,fail)=>entry.file(ok,fail));
   items.push({file,name:path+file.name});
  }else if(entry.isDirectory){
   const reader=entry.createReader();
   while(true){
    const batch=await new Promise((ok,fail)=>reader.readEntries(ok,fail));
    if(!batch.length)break;
    for(const child of batch)await walk(child,path+(child.isDirectory?child.name+'/':''),items);
   }
  }
 }
 drop.ondragover=e=>{e.preventDefault();drop.classList.add('dragging')};
 drop.ondragleave=()=>drop.classList.remove('dragging');
 drop.ondrop=async e=>{
  e.preventDefault();drop.classList.remove('dragging');
  if(reading||busy)return;
  reading=true;update();
  try{
   const list=Array.from(e.dataTransfer.items,item=>item.webkitGetAsEntry?.()).filter(Boolean);
   if(list.some(item=>item.isDirectory)){
    if(list.length!==1)throw Error('Drop one incident folder at a time.');
    const items=[];
    await walk(list[0],'',items);
    accept(items,list[0].name);
   }else accept(Array.from(e.dataTransfer.files,file=>({file,name:file.name})));
  }catch(err){message(err.message)}
  finally{reading=false;update()}
 };

 function checkAlert(content){
  let parsed;
  try{parsed=JSON.parse(content)}
  catch{throw Error('Invalid alert JSON. Check quotes, commas and brackets.')}
  const alerts=Array.isArray(parsed)?parsed:[parsed];
  if(!alerts.length||alerts.some(a=>!a||typeof a!=='object'||Array.isArray(a)||!Object.keys(a).length)){
   throw Error('Include at least one nonempty alert object.');
  }
  return alerts[0];
 }
 function incidentId(alert,sourceName){
  // IDs are visible in report URLs. Avoid copying free-form messages or private identifiers.
  const candidates=[alert.incident_name,alert.incidentName,alert.incident?.name,alert.incident,
   alert.title,alert.name,alert.alert_name,alert.alertName,sourceName,
   [alert.component,alert.category].filter(v=>typeof v==='string').join(' ')];
  let slug='incident';
  for(const name of candidates){
   if(typeof name!=='string'||name.length>160||/[@=\/\\]|\d{7}|[a-z0-9]{20}|\b(?:sk-|ghp_|AKIA|AIza)|(?:secret|password|bearer|api[_ -]?key|token)\b/i.test(name))continue;
   const words=name.normalize('NFKD').toLowerCase().match(/[a-z0-9]+/g);
   if(!words||!/[a-z]/.test(words.join('')))continue;
   // Keep the readable prefix compact and end at a word boundary.
   while(words.join('-').length>19)words.pop();
   if(!words.length)continue;
   slug=words.join('-');
   if(/^(con|prn|aux|nul|com\d|lpt\d)$/.test(slug))slug='incident-'+slug;
   break;
  }
  return slug+'.r'+crypto.randomUUID().slice(0,8);
 }
 async function payload(){
  if(source==='mounted')return {incident_id:$('bundle').value};
  const records=[];
  if(source==='paste'){
   const content=$('alert-text').value.trim();
   if(new Blob([content]).size>limit)throw Error('Paste up to 10 MB of text.');
   records.push({name:/^[\[{]/.test(content)?'alert.json':'incident.txt',content});
  }else{
   const decoder=new TextDecoder('utf-8',{fatal:true});
   for(const {file,name} of files){
    try{
     const buffer=await file.arrayBuffer();
     if(/\.zip$/i.test(name)){
      const bytes=new Uint8Array(buffer);let raw='';
      for(let i=0;i<bytes.length;i+=16384)raw+=String.fromCharCode(...bytes.subarray(i,i+16384));
      records.push({name,content:btoa(raw)});
     }else records.push({name,content:decoder.decode(buffer)});
    }
    catch{throw Error('Cannot read '+name+'. Select a UTF-8 file.')}
   }
  }
  const seed=records.find(f=>f.name.toLowerCase()==='alert.json');
  let alert=seed?checkAlert(seed.content):{};
  if(!seed&&records.length===1&&records[0].name.toLowerCase().endsWith('.json')){
   const data=JSON.parse(records[0].content);alert=Array.isArray(data)?data[0]||{}:data||{};
  }
  alert=alert.alerts?.[0]||alert.alert||alert;
  return {incident_id:incidentId(alert,source==='upload'?uploadName:''),files:records};
 }
 function stage(name){
  const current=name==='ready'?phases.length:phases.findIndex(row=>row.dataset.stage===name);
  phases.forEach((row,index)=>{
   row.classList.toggle('done',index<current);
   row.classList.toggle('current',index===current);
   row.querySelector('small').textContent=index===current?'In progress':'';
  });
  const status=name==='ready'?'Report ready':current<0?'Loading incident…':'Stage '+(current+1)+' of '+phases.length;
  $('live-status').textContent=status;
  chipText(status);
 }
 async function stream(body,retry=true){
  const response=await fetch('/incidents/stream',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  if(!response.ok){
   const info=await response.json().catch(()=>({}));
   // Only retry a rejected new upload, never a started run or an existing bundle.
   if(body.files&&retry&&(response.status===409||info.detail==='Invalid incident ID')){
    const base=response.status===409?body.incident_id.split('.')[0]:'incident';
    const id=base+'.r'+crypto.randomUUID().slice(0,8);
    $('active-id').textContent=id;
    return stream({...body,incident_id:id},false);
   }
   if(response.status===404&&info.detail==='Not Found'){
    // A server started before the UI update may still expose only the ID-based endpoint.
    if(body.files)throw Error('This server needs an update. Open the latest LOCUS instance or restart the server to enable uploads.');
    const legacy=await fetch('/incidents',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    if(legacy.ok)return (await legacy.json()).report;
    throw Error('This bundle is unavailable or already reviewed.');
   }
   throw Error(typeof info.detail==='string'?info.detail:'Unable to load this incident. Check the local service.');
  }
  const reader=response.body.pipeThrough(new TextDecoderStream()).getReader();
  let text='';
  while(true){
   const {value,done}=await reader.read();
   if(done)break;
   text+=value;
   const lines=text.split('\n');
   text=lines.pop();
   for(const line of lines){
    if(!line)continue;
    const event=JSON.parse(line);
    if(event.error)throw Error(event.error);
    if(event.stage)stage(event.stage);
    if(event.report)return event.report;
   }
  }
  throw Error('The connection closed. Check Investigations before retrying.');
 }
 run.onclick=async()=>{
  if(busy)return;
  busy=true;report='';chip.hidden=true;update();message('');
  $('intake-form').inert=true;
  let timer,navigating=false;
  try{
   const body=await payload();
   $('active-id').textContent=body.incident_id;
   $('intake-form').hidden=true;$('live-progress').hidden=false;
   $('launch-title').textContent='Investigating incident';
   dialog.scrollTop=0;
   stage('');$('elapsed').textContent='00:00';
   const start=performance.now();
   timer=setInterval(()=>{
    const t=Math.floor((performance.now()-start)/1000);
    $('elapsed').textContent=[Math.floor(t/60),t%60].map(x=>String(x).padStart(2,'0')).join(':');
   },1000);
   report=await stream(body);
   clearInterval(timer);
   stage('ready');
   $('launch-title').textContent='Report ready';
   reset();$('alert-text').value='';
   if(dialog.open&&!matchMedia('(prefers-reduced-motion: reduce)').matches){
    await new Promise(resolve=>setTimeout(resolve,420));
   }
   if(dialog.open){navigating=true;location.assign(report)}
   else chip.hidden=false;
  }catch(err){
   message(err.message||'Could not start the investigation.');
   chipText('Check incident');
   chip.hidden=dialog.open;
  }finally{
   clearInterval(timer);
   busy=false;update();
   if(!navigating)restoreForm();
  }
 };
 function restoreForm(){
  $('intake-form').hidden=$('intake-form').inert=false;
  $('live-progress').hidden=true;
  $('launch-title').textContent='New investigation';
 }
 window.addEventListener('pageshow',e=>{
  if(e.persisted&&!busy){dialog.close();restoreForm()}
 });
})();
