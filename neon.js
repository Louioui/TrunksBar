// Each contour begins at its strand's landing point. The flight path ends
// with the same tangent as the first edge of the glass tube.
const contours = [
  'M5 7 H44 Q48 7 48 11 Q48 15 44 15 H31 Q29 15 29 17 V60 Q29 65 24 65 Q19 65 19 60 V17 Q19 15 17 15 H5 Q1 15 1 11 Q1 7 5 7 Z',
  'M58 7 H74 C99 7 102 37 80 42 L94 59 Q97 63 93 65 Q89 68 86 64 L67 40 Q64 34 71 34 C88 34 89 16 74 16 H62 V60 Q62 65 57 65 Q53 65 53 60 V13 Q53 7 58 7 Z',
  'M107 7 Q112 7 112 12 V43 C112 62 137 62 137 43 V12 Q137 7 142 7 Q147 7 147 12 V44 C147 73 102 73 102 44 V12 Q102 7 107 7 Z',
  'M158 7 Q162 6 165 11 L190 46 V12 Q190 7 195 7 Q200 7 200 12 V59 Q200 66 195 66 Q192 66 189 62 L163 26 V60 Q163 65 158 65 Q153 65 153 60 V14 Q153 8 158 7 Z',
  'M212 7 Q217 7 217 12 V31 L239 9 Q243 5 246 9 Q249 12 246 16 L226 36 L248 57 Q252 62 248 65 Q245 68 241 64 L220 43 L217 46 V60 Q217 65 212 65 Q207 65 207 60 V12 Q207 7 212 7 Z',
  'M299 12 Q304 16 301 20 Q298 24 293 20 C277 8 258 22 272 29 C281 34 305 33 305 50 C305 71 268 75 255 57 Q252 52 256 49 Q260 46 263 51 C272 63 295 60 295 50 C295 39 269 42 260 31 C247 13 277 -1 299 12 Z'
];
const hues = ['#ff526c','#ff903f','#ffce45','#5eff99','#45caff','#ec73ff'];
const svgNS='http://www.w3.org/2000/svg';
function svgEl(tag,attrs,parent){
  const el=document.createElementNS(svgNS,tag);
  for(const [key,value] of Object.entries(attrs)) el.setAttribute(key,value);
  parent?.append(el);
  return el;
}
const slot=document.querySelector('#logo'), curtain=document.querySelector('#curtain');
const root=document.documentElement;
const sign=svgEl('svg',{viewBox:'0 0 310 100',class:'sign','aria-hidden':'true'},slot);
const letters = contours.map((d, i) => {
  const tube = svgEl('g', {class:'glass-letter'}, sign);
  tube.style.color = hues[i];
  const body = svgEl('path', {d, class:'glass-body'}, tube);
  svgEl('path', {d, class:'glass-core'}, tube);
  return body;
});
const caption = svgEl('g', {fill:'#fff6ed'}, sign);
// A single hand-drawn stroke gives the white script the sweep of the wall sign.
svgEl('path', {
  d:'M86 86 C95 86 109 77 119 68 C130 57 122 55 115 65 C109 74 103 85 104 89 C106 94 121 82 120 77 C119 73 112 77 109 82 C118 81 123 75 127 74 C133 71 134 73 131 77 C127 83 123 87 125 87 C129 89 137 80 140 75 C136 81 132 88 136 87 C141 87 150 76 151 72 C151 69 147 71 149 74 C151 76 156 73 157 75 C157 78 149 85 153 86 C159 89 167 76 185 77 Q193 77 199 80',
  class:'glass-script',transform:'translate(10 4)'
}, caption);
svgEl('text',{x:155,y:99,'text-anchor':'middle','font-family':'Arial,sans-serif','font-weight':600,'font-size':5.7,'letter-spacing':2.1},caption).textContent='WEST HOLLYWOOD';
const reduce=matchMedia('(prefers-reduced-motion: reduce)');
let running=false, frame=0, watchdog, sound, replayTrigger;
function buzz(){
  if(sound?.state!=='running')return;
  const oscillator=sound.createOscillator(), gain=sound.createGain(), t=sound.currentTime;
  oscillator.type='sawtooth';oscillator.frequency.value=60;
  gain.gain.setValueAtTime(.012,t);gain.gain.exponentialRampToValueAtTime(.0001,t+.18);
  oscillator.connect(gain).connect(sound.destination);oscillator.start(t);oscillator.stop(t+.2);
}
function finish(){
  clearTimeout(watchdog);
  running=false;cancelAnimationFrame(frame);
  root.classList.remove('intro-void');
  letters.forEach(path=>{const tube=path.parentNode;tube.removeAttribute('stroke-dasharray');tube.removeAttribute('stroke-dashoffset');tube.classList.remove('lit','flicker')});
  sign.querySelectorAll('.flight').forEach(p=>p.remove());
  caption.style.opacity='';sign.removeAttribute('style');sign.classList.remove('flying');
  slot.append(sign);curtain.hidden=true;curtain.style.opacity='';
  document.querySelector('main').inert=false;document.querySelector('header').inert=false;
  const trigger=replayTrigger;
  replayTrigger=null;
  trigger?.focus();
}
const smooth=t=>t*t*(3-2*t);
const clamp=t=>Math.max(0,Math.min(1,t));
function play(trigger=null){
  if(running)finish();
  if(reduce.matches || root.classList.contains("a11y-motion") || document.body.classList.contains("compact")){finish();return}
  replayTrigger=trigger;
  watchdog=setTimeout(finish,7000);
  root.classList.add('js','intro-void');
  window.scrollTo({top:0,behavior:'instant'});running=true;curtain.hidden=false;
  document.querySelector('main').inert=true;document.querySelector('header').inert=true;
  const width=Math.min(innerWidth*.77,620), scale=width/310, height=100*scale;
  const left=(innerWidth-width)/2, top=(innerHeight-height)/2;
  document.body.append(sign);sign.classList.add('flying');
  Object.assign(sign.style,{left:left+'px',top:top+'px',width:width+'px',height:height+'px'});
  caption.style.opacity=0;
  const spread=innerWidth/scale, rise=innerHeight/scale;
  const starts=[[-spread,-rise*.3],[60,-rise],[spread+155,-rise*.3],[-spread,rise*.7],[spread+155,rise*.5],[180,rise+50]];
  const tracks=letters.map((letter,i)=>{
    const length=letter.getTotalLength(), tube=letter.parentNode;
    const origin=letter.getPointAtLength(0),[sx,sy]=starts[i],x=origin.x,y=origin.y;
    const leading=letter.getPointAtLength(1);
    const dx=leading.x-x, dy=leading.y-y;
    const tangent=28/Math.hypot(dx,dy);
    const path=svgEl('path',{class:'flight tubes',d:'M'+sx+' '+sy+' C'+(sx*.4+130)+' '+(sy*1.3)+' '+(x+(i%2?105:-130))+' '+(-sy*.27)+' '+(x-48)+' '+(y+(i%2?46:-50))+' S'+(x-dx*tangent)+' '+(y-dy*tangent)+' '+x+' '+y},sign);
    path.style.color=hues[i];
    const tip=svgEl('circle',{class:'flight',r:1.75,fill:'white'},sign);
    tip.style.filter='drop-shadow(0 0 2px '+hues[i]+')';
    const flight=path.getTotalLength();
    tube.setAttribute('stroke-dasharray',length+' '+(length+1));tube.setAttribute('stroke-dashoffset',length);
    path.style.visibility='hidden';tip.style.visibility='hidden';
    return {letter,tube,path,tip,length,flight,done:false,tailVisible:false};
  });
  const start=performance.now();
  let ignited=false, dock;
  function animate(now){
    const t=now-start;
    if(!ignited)tracks.forEach((track,i)=>{
      const age=t-100-i*40;
      if(age<0 || track.done)return;
      const {letter,tube,path,tip,length,flight}=track;
      const flightTime=980+i*18, ft=clamp(age/flightTime);
      const trace=smooth(clamp((age-flightTime)/950));
      if(trace===1){
        track.done=true;path.style.visibility='hidden';tip.style.visibility='hidden';
        tube.setAttribute('stroke-dashoffset',0);
        return;
      }
      const tail=Math.min(110,flight*.38)*(1-clamp(trace*2));
      const distance=flight*(1-Math.pow(1-ft,1.5));
      const show=Math.min(tail,distance);
      const tailVisible=show>.1;
      if(tailVisible!==track.tailVisible){
        track.tailVisible=tailVisible;path.style.visibility=tailVisible?'visible':'hidden';
      }
      if(tailVisible){
        path.setAttribute('stroke-dasharray',show+' '+(flight+1));
        path.setAttribute('stroke-dashoffset',-(distance-show));
      }
      if(trace>0)tube.setAttribute('stroke-dashoffset',length*(1-trace));
      const pos=trace?letter.getPointAtLength(length*trace):path.getPointAtLength(distance);
      tip.setAttribute('cx',pos.x);tip.setAttribute('cy',pos.y);tip.style.visibility='visible';
    });
    if(t>=2320&&!ignited){
      ignited=true;letters.forEach((path,i)=>{const p=path.parentNode;p.removeAttribute('stroke-dasharray');p.removeAttribute('stroke-dashoffset');p.classList.add('lit');if(i>=4)p.classList.add('flicker')});buzz();
    }
    if(ignited)caption.style.opacity=clamp((t-2320)/150);
    if(t>=2820){
      if(!dock){
        dock=slot.getBoundingClientRect();
        root.classList.remove('intro-void');
      }
      const f=smooth(clamp((t-2820)/740));
      sign.style.transform='translate('+((dock.left-left)*f)+'px,'+((dock.top-top)*f)+'px) scale('+(1+(dock.width/width-1)*f)+')';
      curtain.style.opacity=1-f;
      if(f===1){finish();return}
    }
    frame=requestAnimationFrame(animate);
  }
  frame=requestAnimationFrame(animate);
}
document.querySelectorAll('.replay').forEach(btn=>btn.onclick=()=>{
  if(!reduce.matches)try{sound??=new AudioContext();sound.resume().catch(()=>{})}catch{}
  play(btn);
});
window.addEventListener('resize',()=>{if(running)finish()});
reduce.addEventListener('change',()=>{if(running&&reduce.matches)finish()});
window.addEventListener('keydown',e=>{if(running&&(e.key==='Escape'||e.key==='Tab'))finish()});
(() => {
  if (!document.body || document.querySelector('.a11y-widget')) return;
  const storageKey = 'trunks-a11y';
  const options = [
    {key: 'text', cls: 'a11y-text-lg', label: 'Larger text'},
    {key: 'contrast', cls: 'a11y-contrast', label: 'High contrast'},
    {key: 'links', cls: 'a11y-links', label: 'Highlight links'},
    {key: 'font', cls: 'a11y-font', label: 'Readable font'},
    {key: 'motion', cls: 'a11y-motion', label: 'Pause animations'},
  ];
  let state = {};
  try { state = JSON.parse(localStorage.getItem(storageKey) || '{}') || {}; } catch {}
  const apply = () => {
    for (const opt of options) root.classList.toggle(opt.cls, Boolean(state[opt.key]));
    if (state.motion && running) finish();
    try { localStorage.setItem(storageKey, JSON.stringify(state)); } catch {}
  };
  apply();

  const wrap = document.createElement('div');
  wrap.className = 'a11y-widget';
  const toggle = document.createElement('button');
  toggle.type = 'button';
  toggle.className = 'a11y-toggle';
  toggle.setAttribute('aria-expanded', 'false');
  toggle.setAttribute('aria-controls', 'a11y-panel');
  toggle.setAttribute('aria-label', 'Accessibility options');
  const icon = svgEl('svg', {viewBox: '0 0 24 24', width: '18', height: '18', fill: 'currentColor', 'aria-hidden': 'true'}, toggle);
  svgEl('path', {d: 'M12 2a2 2 0 1 1 0 4 2 2 0 0 1 0-4Zm9 7h-6v13h-2v-6h-2v6H9V9H3V7h18v2Z'}, icon);
  const labelSpan = document.createElement('span');
  labelSpan.textContent = 'Accessibility';
  toggle.append(labelSpan);

  const panel = document.createElement('section');
  panel.id = 'a11y-panel';
  panel.className = 'a11y-panel';
  panel.hidden = true;
  panel.setAttribute('role', 'dialog');
  panel.setAttribute('aria-label', 'Accessibility options');

  const head = document.createElement('div');
  head.className = 'a11y-panel-head';
  const heading = document.createElement('h2');
  heading.textContent = 'Accessibility';
  const close = document.createElement('button');
  close.type = 'button';
  close.className = 'a11y-close';
  close.textContent = 'Close';
  head.append(heading, close);

  const list = document.createElement('div');
  list.className = 'a11y-options';
  const buttons = options.map(opt => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'a11y-opt';
    const on = Boolean(state[opt.key]);
    btn.setAttribute('aria-pressed', String(on));
    const name = document.createElement('span');
    name.textContent = opt.label;
    const status = document.createElement('span');
    status.textContent = on ? 'On' : 'Off';
    btn.append(name, status);
    btn.addEventListener('click', () => {
      state[opt.key] = !state[opt.key];
      const active = Boolean(state[opt.key]);
      btn.setAttribute('aria-pressed', String(active));
      status.textContent = active ? 'On' : 'Off';
      apply();
    });
    list.append(btn);
    return {opt, btn, status};
  });

  const reset = document.createElement('button');
  reset.type = 'button';
  reset.className = 'a11y-reset';
  reset.textContent = 'Reset all settings';
  reset.addEventListener('click', () => {
    state = {};
    for (const {btn, status} of buttons) {
      btn.setAttribute('aria-pressed', 'false');
      status.textContent = 'Off';
    }
    apply();
  });

  const foot = document.createElement('div');
  foot.className = 'a11y-panel-foot';
  const stmt = document.createElement('a');
  stmt.href = '/accessibility';
  stmt.textContent = 'Accessibility statement';
  const help = document.createElement('a');
  help.href = 'tel:+13106521015';
  help.textContent = 'Need help? Call (310) 652-1015';
  foot.append(reset, stmt, help);

  panel.append(head, list, foot);
  wrap.append(panel, toggle);
  document.body.append(wrap);

  const setOpen = open => {
    panel.hidden = !open;
    toggle.setAttribute('aria-expanded', String(open));
    if (open) close.focus();
    else toggle.focus();
  };
  toggle.addEventListener('click', () => setOpen(panel.hidden));
  close.addEventListener('click', () => setOpen(false));
  window.addEventListener('keydown', e => {
    if (e.key === 'Escape' && !panel.hidden) setOpen(false);
  });
})();
root.classList.add('neon-ready');
if(curtain) {
  window.trunksIntroCleanup?.();
  if(!root.classList.contains('intro-void') || location.hash || curtain.hidden) finish();
  else play();
}
