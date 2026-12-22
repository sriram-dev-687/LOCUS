// Keep the select as the value source and a native fallback for older browsers.
if ('showPopover' in HTMLElement.prototype) {
 for (const select of document.querySelectorAll('.picker select')) enhancePicker(select);
}

function enhancePicker(select) {
 const root=select.parentElement;
 const trigger=document.createElement('button');
 const list=document.createElement('div');
 const label=select.labels[0];
 const name=label?.textContent||select.getAttribute('aria-label');
 trigger.type='button';
 trigger.id=select.id+'-trigger';
 trigger.className='picker-trigger';
 trigger.setAttribute('role','combobox');
 trigger.setAttribute('aria-label',name);
 trigger.setAttribute('aria-expanded','false');
 trigger.setAttribute('aria-haspopup','listbox');
 list.id=select.id+'-options';
 list.className='picker-list';
 list.popover='manual';
 list.setAttribute('role','listbox');
 list.setAttribute('aria-label',name);
 trigger.setAttribute('aria-controls',list.id);
 if(label)label.htmlFor=trigger.id;

 const options=Array.from(select.options,(item,index)=>{
  const row=document.createElement('div');
  row.id=list.id+'-'+index;
  row.textContent=item.label;
  row.setAttribute('role','option');
  row.addEventListener('pointermove',()=>highlight(index,false));
  row.addEventListener('click',()=>commit(index));
  list.append(row);
  return row;
 });
 select.after(trigger,list);
 select.hidden=true;
 let active=-1,typed='',typingTimer;
 const opened=()=>list.matches(':popover-open');
 function sync(){
  trigger.disabled=select.disabled;
  trigger.textContent=select.selectedOptions[0].label;
  options.forEach((row,i)=>row.setAttribute('aria-selected',String(i===select.selectedIndex)));
 }
 function highlight(i,scroll=true){
  options[active]?.classList.remove('active');
  active=i;
  const row=options[i];
  row.classList.add('active');
  trigger.setAttribute('aria-activedescendant',row.id);
  if(scroll){
   const top=row.offsetTop,bottom=top+row.offsetHeight;
   if(top<list.scrollTop)list.scrollTop=top;
   if(bottom>list.scrollTop+list.clientHeight)list.scrollTop=bottom-list.clientHeight;
  }
 }
 function position(){
  const box=trigger.getBoundingClientRect();
  const above=box.top-14,below=innerHeight-box.bottom-14;
  const width=Math.min(innerWidth-20,Math.max(box.width,194));
  list.style.width=width+'px';
  list.style.left=Math.max(10,Math.min(innerWidth-width-10,box.right-width))+'px';
  const up=below<Math.min(280,list.scrollHeight+2)&&above>below;
  list.style.maxHeight=Math.min(280,up?above:below)+'px';
  list.style.top=up?'auto':box.bottom+6+'px';
  list.style.bottom=up?innerHeight-box.top+6+'px':'auto';
  list.style.transformOrigin=up?'bottom':'top';
 }
 function reposition(e){
  if(e.target===list)return;
  const box=trigger.getBoundingClientRect();
  if(box.bottom<=0||box.top>=innerHeight)close();
  else position();
 }
 function open(){
  trigger.focus({preventScroll:true});
  list.showPopover();
  position();
  trigger.setAttribute('aria-expanded','true');
  highlight(select.selectedIndex);
  window.addEventListener('resize',reposition);
  window.addEventListener('scroll',reposition,true);
 }
 function close(){
  if(!opened())return;
  list.hidePopover();
  trigger.setAttribute('aria-expanded','false');
  trigger.removeAttribute('aria-activedescendant');
  typed='';
  window.removeEventListener('resize',reposition);
  window.removeEventListener('scroll',reposition,true);
 }
 function commit(i){
  select.selectedIndex=i;
  select.dispatchEvent(new Event('change',{bubbles:true}));
  close();
  trigger.focus({preventScroll:true});
 }
 select.addEventListener('change',sync);
 new MutationObserver(sync).observe(select,{attributeFilter:['disabled']});
 trigger.onclick=()=>opened()?close():open();
 list.onmousedown=e=>e.preventDefault();
 document.addEventListener('pointerdown',e=>{if(!root.contains(e.target))close()});
 document.addEventListener('focusin',e=>{if(!root.contains(e.target))close()});
 root.closest('dialog')?.addEventListener('close',close);
 trigger.addEventListener('keydown',e=>{
  if(e.ctrlKey||e.metaKey)return;
  if(e.key==='Tab'){close();return}
  if(e.key==='Escape'){
   if(opened()){e.preventDefault();e.stopPropagation();close()}
   return;
  }
  if(e.key==='Enter'||e.key===' '){
   e.preventDefault();
   if(opened())commit(active);else open();
   return;
  }
  const move=['ArrowDown','ArrowUp','Home','End'].includes(e.key);
  if(!move&&e.key.length!==1)return;
  e.preventDefault();
  if(!opened())open();
  if(e.key==='ArrowDown')highlight(Math.min(options.length-1,active+1));
  else if(e.key==='ArrowUp')highlight(Math.max(0,active-1));
  else if(e.key==='Home')highlight(0);
  else if(e.key==='End')highlight(options.length-1);
  else{
   typed+=e.key.toLowerCase();
   clearTimeout(typingTimer);
   typingTimer=setTimeout(()=>{typed=''},600);
   const i=options.findIndex(row=>row.textContent.toLowerCase().startsWith(typed));
   if(i>=0)highlight(i);
  }
 });
 sync();
}
