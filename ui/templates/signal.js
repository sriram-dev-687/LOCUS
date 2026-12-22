// The exported disk is static. Only small foreground traces need repainting.
(()=>{
 const canvas=document.getElementById('signal'),ctx=canvas.getContext('2d');
 const scene=document.querySelector('.scene'),orbit=canvas.parentElement;
 const button=document.getElementById('motion'),reduce=matchMedia('(prefers-reduced-motion: reduce)');
 if('IntersectionObserver' in window){
  const reveal=new IntersectionObserver(entries=>{
   for(const entry of entries){
    if(!entry.isIntersecting)continue;
    entry.target.classList.add('in-view');
    reveal.unobserve(entry.target);
   }
  });
  document.querySelectorAll('#investigations,.explore,.closing').forEach(el=>reveal.observe(el));
 }
 if(!ctx)return;
 const tau=Math.PI*2;
 let paused=reduce.matches,visible=true,time=0,last=0,frame=0;
 let dx=0,dy=0,targetX=0,targetY=0;
 let seed=345;
 const rand=()=>((seed=Math.imul(seed,1664525)+1013904223>>>0)/4294967296);
 const dust=Array.from({length:520},()=>({
  x:rand()*7-3.5,
  y:(rand()-.5)*Math.pow(rand(),1.8)*2.6,
  speed:.14+rand()*.56,
  phase:rand()*tau,
  radius:.002+rand()**3*.01
 }));
 const streams=Array.from({length:38},(_,i)=>({
  r:.937+rand()**2*.58,
  speed:(.19+rand()*.46)*(i%3===0?-1:1),
  phase:rand()*tau,
  length:.03+rand()*.22
 }));

 function paint(){
  const W=canvas.width,H=canvas.height,r=W/8;
  ctx.setTransform(1,0,0,1,0,0);
  ctx.clearRect(0,0,W,H);
  ctx.translate(W*.5,H*.5);
  ctx.scale(r,r);ctx.rotate(-.32);
  ctx.globalCompositeOperation='lighter';
  for(const star of dust){
   const x=((star.x+3.5+star.speed*time)%7)-3.5;
   const y=star.y+.105*Math.exp(-1.1*x*x)+.008*Math.sin(star.phase+x*6);
   if(x*x+y*y<.89&&Math.abs(y)>.18)continue;
   const visibility=Math.max(0,Math.min(1,3.45-Math.abs(x)));
   ctx.globalAlpha=(.38+.33*Math.cos(star.phase+time*2))*visibility;
   ctx.fillStyle='#ffb481';ctx.beginPath();
   ctx.ellipse(x,y,star.radius*2,star.radius,.02,0,tau);ctx.fill();
  }
  ctx.lineCap='round';
  for(const s of streams){
   const t=s.phase+time*s.speed/s.r;
   ctx.beginPath();ctx.arc(0,0,s.r,t,t+s.length);
   ctx.strokeStyle='#ff793d';ctx.lineWidth=.0026;
   ctx.globalAlpha=.12+.1*Math.cos(t*3);ctx.stroke();
   ctx.fillStyle='#ffca90';ctx.globalAlpha=.72;
   const tip=s.speed<0?t:t+s.length;
   ctx.beginPath();ctx.arc(s.r*Math.cos(tip),s.r*Math.sin(tip),.005,0,tau);ctx.fill();
  }
  // A slow pulse of scattered light follows the hot inner rim.
  const a=-time*.43;
  const x=.96*Math.cos(a),y=.96*Math.sin(a);
  const flare=ctx.createRadialGradient(x,y,0,x,y,.66);
  flare.addColorStop(0,'#ffb273');flare.addColorStop(.22,'#fb6019a0');flare.addColorStop(1,'#ff350000');
  ctx.fillStyle=flare;ctx.globalAlpha=.53;ctx.fillRect(x-.7,y-.7,1.4,1.4);
  ctx.lineWidth=.016;ctx.globalAlpha=.18+.08*Math.sin(time*1.25);ctx.strokeStyle='#ffd59b';
  ctx.beginPath();ctx.arc(0,0,.94,0,tau);ctx.stroke();
 }

 function resize(){
  const width=Math.min(2100,Math.round(canvas.clientWidth*Math.min(window.devicePixelRatio,1.75)));
  canvas.width=width;canvas.height=Math.round(width*.625);paint();
 }
 function tick(now){
  if(now-last>=32){
   time+=Math.min(.06,(now-last)*.001);
   last=now;dx+=(targetX-dx)*.08;dy+=(targetY-dy)*.08;
   orbit.style.translate='calc(-50% + '+dx.toFixed(2)+'px) calc(-50% + '+dy.toFixed(2)+'px)';
   orbit.style.rotate=(1.6*Math.sin(time*.29)+dx*.07).toFixed(3)+'deg';
   orbit.style.scale=String(1+.014*Math.sin(time*.34));
   paint();
  }
  frame=requestAnimationFrame(tick);
 }
 function sync(){
  cancelAnimationFrame(frame);
  document.body.classList.toggle('paused',paused);
  button.classList.toggle('paused',paused);
  button.setAttribute('aria-label',paused?'Play animation':'Pause animation');
  button.setAttribute('aria-pressed',String(paused));
  if(!paused&&visible&&!document.hidden)frame=requestAnimationFrame(tick);
 }
 scene.addEventListener('pointermove',e=>{
  if(paused||e.pointerType!=='mouse')return;
  const box=scene.getBoundingClientRect();
  targetX=14*((e.clientX-box.left)/box.width-.5);
  targetY=12*((e.clientY-box.top)/box.height-.5);
 });
 scene.onpointerleave=()=>{targetX=targetY=0};
 button.hidden=false;button.onclick=()=>{paused=!paused;sync()};
 reduce.addEventListener('change',()=>{paused=reduce.matches;sync()});
 document.addEventListener('visibilitychange',sync);
 if('IntersectionObserver' in window)new IntersectionObserver(([entry])=>{visible=entry.isIntersecting;sync()}).observe(scene);
 new ResizeObserver(resize).observe(canvas);
 resize();sync();
})();
