// Native scrolling drives every scene. No input events are intercepted for scrolling.
(()=>{
 const hero=document.querySelector('.hero'),heroLayer=hero.querySelector('.hero-layer');
 const intro=hero.querySelector('.intro'),sight=hero.querySelector('.sight');
 const demo=document.querySelector('.demo'),replay=document.querySelector('.replay-band');
 const closer=document.querySelector('.closing'),horizon=closer.querySelector('.horizon');
 const header=document.querySelector('header'),motion=document.querySelector('#motion');
 const reduce=matchMedia('(prefers-reduced-motion: reduce)');
 const track=document.querySelector('#playbooks');
 const pin=track?.querySelector('.book-pin');
 const controls=[...document.querySelectorAll('.book-link')];
 const sheets=controls.map(c=>document.getElementById(c.getAttribute('aria-controls')));
 const clamp=(v,min=0,max=1)=>Math.max(min,Math.min(max,v));
 const px=v=>v.toFixed(2)+'px';
 let active=0,travel=0,offset=0,frame=0,measure=true,enabled=false;
 let x=0,y=0,toX=0,toY=0;

 function select(next){
  if(next===active)return;
  track.style.setProperty('--direction',next>active?1:-1);
  controls[active].setAttribute('aria-pressed','false');
  sheets[active].hidden=true;
  controls[next].setAttribute('aria-pressed','true');
  sheets[next].hidden=false;
  active=next;
 }
 function jump(index){
  select(index);
  if(travel){
   // All destinations have the same sticky position, so a direct jump skips intermediate examples.
   const top=scrollY+track.getBoundingClientRect().top-offset;
   window.scrollTo({top:top+travel*(index+.5)/controls.length,behavior:'instant'});
  }
  request();
 }
 controls.forEach((control,index)=>{
  control.onclick=()=>jump(index);
  control.onkeydown=e=>{
   const dest={ArrowLeft:index-1,ArrowRight:index+1,Home:0,End:controls.length-1}[e.key];
   if(dest===undefined)return;
   e.preventDefault();
   const target=(dest+controls.length)%controls.length;
   controls[target].focus({preventScroll:true});
   jump(target);
  };
 });
 function layout(){
  enabled=!reduce.matches&&!document.body.classList.contains('paused');
  document.body.classList.toggle('depth',enabled);
  offset=header.offsetHeight;
  if(!track)return;
  // Measure the actual frame after responsive layout, including browser zoom.
  const canPin=enabled&&controls.length>1&&innerWidth>740&&
   pin.offsetHeight<=innerHeight-offset+1;
  travel=canPin?Math.round(Math.min(710,innerHeight*.63)*controls.length):0;
  track.style.setProperty('--travel',travel+'px');
  track.classList.toggle('pinned',canPin);
  if(!enabled){
   track.classList.remove('running');
   for(const sheet of sheets){
    sheet.querySelectorAll('.graticule,.book-art,figcaption').forEach(el=>el.style.removeProperty('translate'));
   }
  }
 }
 function progress(value){
  controls.forEach((control,i)=>{
   const level=travel?clamp(value-i,i===active ? .09 : 0):Number(i===active);
   control.style.setProperty('--fill',level.toFixed(3));
  });
 }
 function depth(rect){
  const position=travel?clamp((offset-rect.top)/travel)*controls.length:0;
  if(travel)select(Math.min(controls.length-1,Math.floor(position)));
  progress(position);
  if(!enabled||rect.bottom<0||rect.top>innerHeight)return;
  track.classList.add('running');
  const sheet=sheets[active];
  const art=sheet.querySelector('.book-art');
  const zone=clamp((innerHeight*.5-(rect.top+rect.height/2))/innerHeight,-1,1);
  // Layers separate as the section enters and travel in opposite directions during each chapter.
  const entrance=travel?clamp((rect.top-offset)/innerHeight):0;
  const exit=travel?clamp((innerHeight-rect.bottom)/innerHeight):0;
  const phase=travel?clamp(position-active)*2-1:zone*2;
  const sweep=travel?entrance-exit:zone;
  const shift=phase*.8+sweep;
  const mobile=innerWidth<=740;
  const amplitude=mobile ? .62 : 1;
  sheet.style.setProperty('--slide',px(shift*15+x*19));
  sheet.style.setProperty('--lift',px((shift*21+y*15)*amplitude));
  sheet.style.setProperty('--growth',(shift*.027+y*.021).toFixed(4));
  sheet.style.setProperty('--grid-x',px(-x*14));
  sheet.style.setProperty('--grid-y',px(-shift*12-y*14));
  sheet.style.setProperty('--tilt-x',(x*8+shift*4).toFixed(2)+'deg');
  sheet.style.setProperty('--tilt-y',(-y*7+shift*4).toFixed(2)+'deg');
  const drift=mobile ? clamp(zone*15,-8,8) : sweep*62-phase*12+y*6;
  art.style.translate=px(x*8)+' '+px(drift);
  art.querySelector('.graticule').style.translate=px(-x*28)+' '+px(-shift*64-y*24);
  art.querySelector('figcaption').style.translate='calc(-50% + '+px(x*17)+') '+px((y*10-shift*9)*amplitude);
 }
 function draw(){
  frame=0;
  if(measure){measure=false;layout()}
  const height=innerHeight;
  const heroBox=hero.getBoundingClientRect(),replayBox=replay.getBoundingClientRect();
  const closingBox=closer.getBoundingClientRect(),trackBox=track?.getBoundingClientRect();
  header.classList.toggle('scrolled',scrollY>32);
  if(enabled){
   if(heroBox.bottom>=0){
    const t=clamp(scrollY/heroBox.height);
    heroLayer.style.transform='translateY('+px(scrollY*.29)+') scale('+(1+t*.32)+')';
    sight.style.rotate=(t*42)+'deg';
    intro.style.transform='translateY('+px(scrollY*.105)+')';
    intro.style.opacity=String(clamp(1-(t-.32)*1.65));
   }
   const pitch=clamp((replayBox.top-height*.34)/(height*.64));
   demo.style.transform='perspective(1450px) rotateX('+(pitch*8)+'deg) scale('+(1-pitch*.062)+')';
   if(closingBox.top<=height){
    const t=clamp((height-closingBox.top)/closingBox.height);
    horizon.style.transform='translateY('+px((t-1)*100)+') scale('+(1.18-t*.18)+')';
   }
  }else{
   for(const el of [intro,heroLayer,sight,demo,horizon])el.removeAttribute('style');
  }
  x+=(toX-x)*.12;y+=(toY-y)*.12;
  if(track)depth(trackBox);
  if(enabled&&(Math.abs(toX-x)+Math.abs(toY-y)>.003))request();
 }
 function request(){if(!frame)frame=requestAnimationFrame(draw)}
 function resize(){measure=true;request()}
 pin?.addEventListener('pointermove',e=>{
  if(!enabled||e.pointerType!=='mouse')return;
  const box=pin.getBoundingClientRect();
  toX=clamp((e.clientX-box.left)/box.width)*2-1;
  toY=clamp((e.clientY-box.top)/box.height)*2-1;
  request();
 });
 pin?.addEventListener('pointerleave',()=>{toX=toY=0;request()});
 window.addEventListener('scroll',request,{passive:true});
 window.addEventListener('resize',resize);
 window.addEventListener('pageshow',resize);
 motion.addEventListener('click',resize);
 reduce.addEventListener('change',resize);
 if(pin&&'ResizeObserver' in window){
  const observer=new ResizeObserver(resize);
  observer.observe(pin);
  observer.observe(document.querySelector('#investigations'));
 }
 document.fonts.ready.then(resize);
 draw();
})();
