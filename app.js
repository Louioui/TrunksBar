const $ = selector => document.querySelector(selector);
const maps = 'https://www.google.com/maps/search/?api=1&query=Trunks+Bar+8809+Santa+Monica+Blvd+West+Hollywood+CA+90069';
document.querySelectorAll('.directions').forEach(link => link.href = maps);
const icons = {
  replay:'M3 10a9 9 0 1 1 1 7 M3 4v6h6', pin:'M19 10c0 5-7 11-7 11S5 15 5 10a7 7 0 1 1 14 0Z M14.5 10a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0Z',
  phone:'M5 3h4l2 5-3 2c1 3 3 5 6 6l2-3 5 2v4q0 2-2 2C10 21 3 14 3 5q0-2 2-2Z', arrow:'M5 12h14m-6-6 6 6-6 6',
  search:'M16 10a6 6 0 1 1-12 0 6 6 0 1 1 12 0Zm-2 5 6 6', clock:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0Zm-9-5v5l4 2', door:'M3 21h18M6 21V4l12-2v19m-4-9h1'
};
document.querySelectorAll('[data-icon]').forEach(el => {
  el.outerHTML = '<svg aria-hidden="true" class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="'+icons[el.dataset.icon]+'"/></svg>';
});
const menu = window.barMenu || {
  'Happy Hour':[['Well Drinks & Shots',7],['Imported Beer',6],['Domestic Beer',5],['All Wine','$2 off']],
  Cocktails:[['Trunks Bull',17],['Casamigos Paloma',17],['Trunks Mule',17],['Absolut Mule',16],['Trunks Cadillac',16],['Trunks Pineapple Fashioned',15],['Sex on the Beach',13],['Cosmopolitan',13]],
  'Beer & Seltzers':[['Michelob Ultra',6],['Budweiser',6],['Bud Light',6],['Dos Equis XX',8],['Modelo Especial',8],['Heineken',8],['Corona',8],['Heineken 0.0',8],['Nutrl',8],['White Claw',10]],
  Wine:[['Chandon Champagne',14],['Freixenet Champagne',11],['The Beach Rosé',9],['CK Mondavi Merlot / Cab / Chardonnay',8],['Clous du Bois Merlot / Cab',10]],
  Tequila:[['Don Julio 1942',35],['Clase Azul Reposado',35],['Don Julio Rosado',25],['Casamigos Añejo / Mezcal',19],['Don Julio Añejo',19],['Casamigos / Don Julio Reposado',18],['Casamigos / Don Julio Blanco',17],['Ilegal Mezcal',15],['Cazadores Reposado',14],['Cazadores Blanco',13]],
  Vodka:[['Grey Goose',15],['Ketel One',14],["Tito's",13],['Absolut',13],['Svedka House Vodka',11]]
};
const drinks = {'Happy Hour': menu['Happy Hour'], ...menu};
const escapeText = value => String(value).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
const hours = window.hours || {opens:13,ends:20};
const clockHour = h => (h%12 || 12)+(h%24<12?' AM':' PM');
const happyTimes = clockHour(hours.opens)+'–'+clockHour(hours.ends);
if($('.happy-times')) $('.happy-times').textContent='Daily · '+happyTimes;
let category = 'All';
const normalize = s => s.normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase();
function renderMenu(){
  const query = normalize($('.search input').value.trim());
  $('#results').innerHTML = Object.entries(drinks).filter(([name])=>category==='All'||category===name).map(([name,items])=>{
    const rows = items.filter(([item])=>normalize(name+' '+item).includes(query));
    if (!rows.length) return '';
    return '<section class="group"><h3 class="category-title">'+name+(name==='Happy Hour'?' · Daily '+happyTimes:'')+'</h3><div class="items">'+rows.map(([item,price])=>'<div class="item"><span>'+escapeText(item)+'</span><b class="price">'+(typeof price==='number'?'$':'')+escapeText(price)+'</b></div>').join('')+'</div></section>';
  }).join('') || '<p>No matching drinks. Try another name or category.</p>';
}
for (const name of ['All',...Object.keys(drinks)]){
  const btn = document.createElement('button');
  btn.textContent=name;
  btn.setAttribute('aria-pressed',name===category);
  btn.onclick=()=>{category=name;$('.tabs [aria-pressed=true]').setAttribute('aria-pressed',false);btn.setAttribute('aria-pressed',true);renderMenu()};
  $('.tabs').append(btn);
}
$('.search input').oninput=renderMenu;
renderMenu();

const local = new Intl.DateTimeFormat('en-US',{timeZone:'America/Los_Angeles',hour:'2-digit',minute:'2-digit',hourCycle:'h23',weekday:'short',year:'numeric',month:'2-digit',day:'2-digit'});
const parts = date => Object.fromEntries(local.formatToParts(date).map(p=>[p.type,p.value]));
const events = [['Christmas',12,25],["New Year’s Eve",12,31],['National Margarita Day',2,22]];
const stamp = date => date.toISOString().replace(/[-:]/g,'').replace(/\.\d{3}/,'');
function eventDate(month,day,year,hour){
  // All three annual events occur during Pacific Standard Time.
  return new Date(Date.UTC(year,month-1,day,hour+8));
}
function updateStatus(now=new Date()){
  const p=parts(now), hour=Number(p.hour);
  const holiday=window.specialDates ? window.specialDates.some(s=>s.startsWith(p.year+"-"+p.month+"-"+p.day+"T11:00")) : events.some(([,m,d])=>m===+p.month&&d===+p.day);
  const open=hour<2 || hour>=(holiday?11:p.weekday==='Sun'?12:13);
  const happy=open&&hour>=hours.opens&&hour<hours.ends;
  $('#status').textContent=happy?'Happy hour now':open?'Open now':'Currently closed';
  $('.status').classList.toggle('closed',!open);
  $('.status').classList.toggle('happy',happy);
  const specials = $('#live-specials');
  if (specials) specials.hidden = !happy;
  const localMinute = `${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}`;
  let showEvent = !(happy && specials);
  for (const card of document.querySelectorAll('.next-event')) {
    card.hidden = !showEvent || card.dataset.end <= localMinute;
    if (!card.hidden) {
      card.querySelector('.event-label').textContent = card.dataset.start <= localMinute ? 'Happening now' : 'Up next';
      showEvent = false;
    }
  }
}
function renderEvents(now=new Date()){
  if(window.barMenu)return;
  const year=Number(parts(now).year);
  $('.event-grid').innerHTML=events.map(([title,m,d])=>{
    const y=now>=eventDate(m,d+1,year,2)?year+1:year;
    const start=eventDate(m,d,y,11), end=eventDate(m,d+1,y,2);
    const date=start.toLocaleDateString('en-US',{timeZone:'America/Los_Angeles',month:'short',day:'numeric',year:'numeric'});
    const id=title.toLowerCase().replace(/[^a-z ]/g,'').replaceAll(' ','-');
    const ics=['BEGIN:VCALENDAR','VERSION:2.0','PRODID:-//Trunks Bar//Events//EN','BEGIN:VEVENT','UID:'+id+'-'+y+'@trunksbar.local','DTSTAMP:'+stamp(now),'DTSTART:'+stamp(start),'DTEND:'+stamp(end),'SUMMARY:'+title+' at Trunks Bar','LOCATION:8809 Santa Monica Blvd\\, West Hollywood\\, CA 90069','END:VEVENT','END:VCALENDAR',''].join('\r\n');
    return '<article><span class="event-date">'+date+'</span><h3>'+title+'</h3><p>11 AM – 2 AM</p><a download="'+id+'.ics" href="data:text/calendar;charset=utf-8,'+encodeURIComponent(ics)+'">Add to calendar ↓</a></article>';
  }).join('');
}
function refreshLiveSections() {
  const now = new Date();
  updateStatus(now);
  renderEvents(now);
  setTimeout(refreshLiveSections, 60000 - now.getTime() % 60000);
}
refreshLiveSections();

document.addEventListener('click', event => {
  const link = event.target.closest('a');
  const token = document.querySelector('meta[name="csrf-token"]');
  if (!link || !token) return;
  const action = link.classList.contains('directions') ? 'directions' : link.protocol === 'tel:' ? 'call' : '';
  if (action) navigator.sendBeacon('/activity/' + action, new URLSearchParams({csrf: token.content}));
});
