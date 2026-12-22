const panel=document.querySelector('aside'),toggle=document.querySelector('.mobile');
function setMenu(open){
 document.body.classList.toggle('open-menu',open);
 toggle.setAttribute('aria-expanded',String(open));
 if(open)panel.querySelector('a').focus();
 else toggle.focus({preventScroll:true});
}
toggle.onclick=()=>setMenu(!document.body.classList.contains('open-menu'));
document.querySelector('.menu').onclick=()=>setMenu(false);
document.addEventListener('keydown',e=>{
 if(e.key==='Escape'&&document.body.classList.contains('open-menu'))setMenu(false);
});
const links=[...panel.querySelectorAll('nav a[href^="#"]')];
panel.addEventListener('click',e=>{
 if(e.target.closest('a')&&document.body.classList.contains('open-menu'))setMenu(false);
});
function mark(){
 const current=window.scrollY+window.innerHeight>=document.documentElement.scrollHeight-1?links.at(-1):links.filter(a=>document.getElementById(a.hash.slice(1))?.getBoundingClientRect().top<138).pop()||links[0];
 for(const a of links)a.classList.toggle('active',a===current);
 if(current&&panel.offsetWidth){
  const r=current.getBoundingClientRect(),nav=panel.querySelector('nav'),box=nav.getBoundingClientRect();
  if(r.top<box.top||r.bottom>box.bottom)nav.scrollTop+=r.top-box.top-30;
 }
}
window.addEventListener('scroll',mark,{passive:true});mark();

