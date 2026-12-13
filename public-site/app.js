const $ = selector => document.querySelector(selector);
const icons = {
  replay:'M3 10a9 9 0 1 1 1 7 M3 4v6h6', pin:'M19 10c0 5-7 11-7 11S5 15 5 10a7 7 0 1 1 14 0Z M14.5 10a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0Z',
  phone:'M5 3h4l2 5-3 2c1 3 3 5 6 6l2-3 5 2v4q0 2-2 2C10 21 3 14 3 5q0-2 2-2Z', arrow:'M5 12h14m-6-6 6 6-6 6',
  search:'M16 10a6 6 0 1 1-12 0 6 6 0 1 1 12 0Zm-2 5 6 6', clock:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0Zm-9-5v5l4 2', door:'M3 21h18M6 21V4l12-2v19m-4-9h1'
};
document.querySelectorAll('[data-icon]').forEach(el => {
  el.outerHTML = '<svg aria-hidden="true" class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="'+icons[el.dataset.icon]+'"/></svg>';
});
const menu = window.barMenu || {
  'Happy Hour':[['Well Drinks & Shots',''],['Imported Beer',''],['Domestic Beer',''],['All Wine','']],
  Cocktails:[['Trunks Bull',''],['Casamigos Paloma',''],['Trunks Mule',''],['Absolut Mule',''],['Trunks Cadillac',''],['Trunks Pineapple Fashioned',''],['Sex on the Beach',''],['Cosmopolitan','']],
  'Beer & Seltzers':[['Michelob Ultra',''],['Budweiser',''],['Bud Light',''],['Dos Equis XX',''],['Modelo Especial',''],['Heineken',''],['Corona',''],['Heineken 0.0',''],['Nutrl',''],['White Claw','']],
  Wine:[['Chandon Champagne',''],['Freixenet Champagne',''],['The Beach Rosé',''],['CK Mondavi Merlot / Cab / Chardonnay',''],['Clous du Bois Merlot / Cab','']],
  Tequila:[['Don Julio 1942',''],['Clase Azul Reposado',''],['Don Julio Rosado',''],['Casamigos Añejo / Mezcal',''],['Don Julio Añejo',''],['Casamigos / Don Julio Reposado',''],['Casamigos / Don Julio Blanco',''],['Ilegal Mezcal',''],['Cazadores Reposado',''],['Cazadores Blanco','']],
  Vodka:[['Grey Goose',''],['Ketel One',''],["Tito's",''],['Absolut',''],['Svedka House Vodka','']]
};
let drinks = {'Happy Hour': menu['Happy Hour'], ...menu};
const escapeText = value => String(value).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
const hours = window.hours || {opens:13,ends:20};
const happyTimes = () => clockHour(hours.opens)+'–'+clockHour(hours.ends);
const happyHoursLabel = $('.happy-times');
const liveSpecials = $('#live-specials');
if (happyHoursLabel) happyHoursLabel.textContent = 'Daily · ' + happyTimes();
let category = 'All';
const searchInput = $('.search input');
const results = $('#results');
const resultStatus = $('#menu-results-status');
const categoryHeading = document.body.classList.contains('compact') ? 'h2' : 'h3';
const normalize = value => value.normalize('NFKD').replace(/\p{M}/gu, '')
  .replace(/['‘’]/g, '').replace(/\p{Pd}/gu, ' ').replaceAll('&', ' and ').toLowerCase();

function renderMenu(menuUpdated = false) {
  const terms = normalize(searchInput.value).split(/\s+/).filter(Boolean);
  let count = 0;
  const groups = Object.entries(drinks)
    .filter(([name]) => category === 'All' || category === name)
    .map(([name, items]) => {
      const matches = items.filter(([item]) => {
        const label = normalize(name + ' ' + item);
        return terms.every(term => label.includes(term));
      });
      if (!matches.length) return '';
      count += matches.length;
      const title = name === 'Happy Hour' ? name + ' · Daily ' + happyTimes() : name;
      const rows = matches.map(([item]) =>
        `<div class="item"><span>${escapeText(item)}</span></div>`
      ).join('');
      return `<section class="group"><${categoryHeading} class="category-title">${escapeText(title)}</${categoryHeading}><div class="items">${rows}</div></section>`;
    }).join('');
  const hasDrinks = Object.values(drinks).some(items => items.length);
  const emptyMessage = hasDrinks ? 'No matching drinks. Try another name or category.' : 'No drinks are listed right now.';
  results.innerHTML = groups || `<p>${emptyMessage}</p>`;
  const message = count ? `${count} ${count === 1 ? 'drink' : 'drinks'} found.` : emptyMessage;
  const announcement = menuUpdated ? 'Menu updated. ' + message : message;
  if (menuUpdated || resultStatus.textContent !== announcement) resultStatus.textContent = announcement;
}
const tabs = $('.tabs');
function renderCategoryTabs() {
  if (category !== 'All' && !drinks[category]?.length) category = 'All';
  tabs.replaceChildren();
  for (const name of ['All', ...Object.keys(drinks).filter(key => drinks[key].length)]) {
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = name;
    button.setAttribute('aria-pressed', name === category);
    tabs.append(button);
  }
}
if (tabs && searchInput && results) {
  renderCategoryTabs();
  tabs.addEventListener('click', event => {
    const button = event.target.closest('button');
    if (!button || !tabs.contains(button)) return;
    category = button.textContent.trim();
    tabs.querySelector('[aria-pressed=true]')?.setAttribute('aria-pressed', false);
    button.setAttribute('aria-pressed', true);
    renderMenu();
  });
  searchInput.oninput = () => renderMenu();
  searchInput.disabled = false;
  if (!window.barMenu) renderMenu();
}

const menuUpdateStatus = $('#menu-update-status');
const nextEvents = $('#next-events');
const eventLineup = $('#home-lineup');
const statusClock = window.venueClock || { now: Date.now, sync() {} };
const menuDateFormat = new Intl.DateTimeFormat('en-US', {dateStyle: 'long', timeZone: 'UTC'});

const stillArtworkInput = '.artwork-loop-toggle input';

function focusedEventControl() {
  const control = document.activeElement?.closest('a, ' + stillArtworkInput);
  const area = control?.closest('#next-events, #home-lineup');
  return area ? { control, area } : null;
}

function refreshEventMarkup(events) {
  const stillEvents = new Set([...nextEvents.querySelectorAll(stillArtworkInput + ':checked')]
    .map(input => input.closest('[data-event-id]').dataset.eventId));
  nextEvents.innerHTML = events.spotlight;
  eventLineup.innerHTML = events.lineup;
  nextEvents.dataset.version = events.version;
  window.specialDates = events.starts;
  for (const input of nextEvents.querySelectorAll(stillArtworkInput)) {
    input.checked = stillEvents.has(input.closest('[data-event-id]').dataset.eventId);
  }
}

function applyMenu(latest) {
  const updatedDrinks = {'Happy Hour': latest.menu['Happy Hour'], ...latest.menu};
  const menuChanged = JSON.stringify(drinks) !== JSON.stringify(updatedDrinks);
  const scheduleChanged = hours.opens !== latest.hours.opens || hours.ends !== latest.hours.ends;
  drinks = updatedDrinks;
  if (menuChanged && tabs) renderCategoryTabs();
  Object.assign(hours, latest.hours);
  if (scheduleChanged && happyHoursLabel) happyHoursLabel.textContent = 'Daily · ' + happyTimes();
  if (menuChanged && liveSpecials) {
    const items = drinks['Happy Hour'].map(([name]) => {
      const item = document.createElement('li');
      const label = document.createElement('span');
      label.textContent = name;
      item.append(label);
      return item;
    });
    liveSpecials.querySelector('ul').replaceChildren(...items);
  }
  if (results && searchInput && (menuChanged || scheduleChanged)) renderMenu(true);
  if (menuUpdateStatus) {
    const updated = Date.parse(hours.menu_updated);
    $('#menu-updated-date').textContent = Number.isFinite(updated)
      ? 'Last updated ' + menuDateFormat.format(updated) + ' · ' : '';
    if (menuChanged || scheduleChanged) menuUpdateStatus.textContent = 'Menu updated';
  }
}
window.addEventListener('trunks:published-menu', event => {
  if (!event.detail || typeof event.detail !== 'object') return;
  applyMenu({menu: {'Happy Hour': [], ...event.detail}, hours});
});
window.addEventListener('trunks:published-happy-hour', event => {
  const parsed = value => { const [hour, minute] = String(value).split(':').map(Number); return hour + minute / 60; };
  applyMenu({menu: drinks, hours: {...hours, opens: parsed(event.detail.opens),
    ends: parsed(event.detail.ends), happy_override: event.detail.mode === 'schedule' ? null : event.detail.mode,
    happy_override_until: event.detail.override_until ? Date.parse(event.detail.override_until) / 1000 : null}});
});

if (window.barMenu) {
  let version = JSON.stringify({menu, hours});
  watchDrinkMenu((latest, requestStartedAt) => {
    statusClock.sync(latest.server_time, requestStartedAt);
    const nextVersion = JSON.stringify({menu: latest.menu, hours: latest.hours});
    if (nextVersion === version && !latest.events) {
      refreshLiveSections();
      return;
    }
    const scrollPosition = window.scrollY;
    const eventFocus = focusedEventControl();
    if (nextVersion !== version) {
      applyMenu(latest);
      version = nextVersion;
    }
    if (nextEvents && latest.events) refreshEventMarkup(latest.events);
    refreshLiveSections(eventFocus, scrollPosition);
  }, () => nextEvents?.dataset.version);
}

const local = new Intl.DateTimeFormat('en-US',{timeZone:'America/Los_Angeles',hour:'2-digit',minute:'2-digit',hourCycle:'h23',weekday:'short',year:'numeric',month:'2-digit',day:'2-digit'});
const parts = date => Object.fromEntries(local.formatToParts(date).map(p=>[p.type,p.value]));
const events = [['Christmas',12,25],["New Year’s Eve",12,31],['National Margarita Day',2,22]];
const stamp = date => date.toISOString().replace(/[-:]/g,'').replace(/\.\d{3}/,'');
function eventDate(month,day,year,hour){
  // All three annual events occur during Pacific Standard Time.
  return new Date(Date.UTC(year,month-1,day,hour+8));
}
function updateStatus(now){
  const statusLabel = $('#status');
  if (!statusLabel) return;
  const p=parts(now), hour=Number(p.hour), localHour=hour+Number(p.minute)/60;
  const earlyOpeningDate=events.some(([,m,d])=>m===+p.month&&d===+p.day);
  const holiday=earlyOpeningDate && (!window.specialDates ||
    window.specialDates.some(s=>s.startsWith(p.year+"-"+p.month+"-"+p.day+"T11:00")));
  const open=hour<2 || hour>=(holiday?11:p.weekday==='Sun'?12:13);
  const override=now.getTime()<hours.happy_override_until*1000 ? hours.happy_override : null;
  const scheduledHappyHour=localHour>=hours.opens&&localHour<hours.ends;
  const happy=open&&(override ? override==='on' : scheduledHappyHour);
  const statusText=happy?'Happy hour now':open?'Open now':'Currently closed';
  if (statusLabel.textContent!==statusText) statusLabel.textContent=statusText;
  $('.status').classList.toggle('closed',!open);
  $('.status').classList.toggle('happy',happy);
  const showSpecials = happy && drinks['Happy Hour'].length > 0;
  if (liveSpecials) {
    liveSpecials.hidden = !showSpecials;
    if (showSpecials) {
      const timeLabel = liveSpecials.querySelector('.board-time');
      const timeText = override === 'on' ? 'Until closing' :
        hours.ends === 24 ? 'Until midnight' : 'Until ' + clockHour(hours.ends, true) + ' today';
      if (timeLabel.textContent !== timeText) timeLabel.textContent = timeText;
    }
  }
  let showEvent = !showSpecials;
  for (const card of document.querySelectorAll('.next-event')) {
    card.hidden = !showEvent || Date.parse(card.dataset.end) <= now.getTime();
    if (!card.hidden) {
      card.querySelector('.event-label').textContent = Date.parse(card.dataset.start) <= now.getTime() ? 'Happening now' : 'Up next';
      showEvent = false;
    }
  }
}
let renderedEventYears;
function renderEvents(now=new Date()){
  if(window.barMenu)return;
  const localYear = Number(parts(now).year);
  const eventYears = events.map(([, month, day]) => {
    let year = localYear - 1;
    while (eventDate(month, day + 1, year, 2) <= now) year++;
    return year;
  });
  const years = eventYears.join(',');
  if (years === renderedEventYears) return;
  renderedEventYears = years;
  const grid = $('.event-grid');
  const focusedDownload = document.activeElement?.getAttribute('download');
  grid.innerHTML=events.map(([title,m,d], index)=>{
    const y = eventYears[index];
    const start=eventDate(m,d,y,11), end=eventDate(m,d+1,y,2);
    const date=start.toLocaleDateString('en-US',{timeZone:'America/Los_Angeles',month:'short',day:'numeric',year:'numeric'});
    const id=title.toLowerCase().replace(/[^a-z ]/g,'').replaceAll(' ','-');
    const ics=['BEGIN:VCALENDAR','VERSION:2.0','PRODID:-//Trunks Bar//Events//EN','BEGIN:VEVENT','UID:'+id+'-'+y+'@trunksbar.local','DTSTAMP:'+stamp(now),'DTSTART:'+stamp(start),'DTEND:'+stamp(end),'SUMMARY:'+title+' at Trunks Bar','LOCATION:8809 Santa Monica Blvd\\, West Hollywood\\, CA 90069','END:VEVENT','END:VCALENDAR',''].join('\r\n');
    return '<article><span class="event-date">'+date+'</span><h3>'+title+'</h3><p>11 AM – 2 AM</p><a download="'+id+'.ics" href="data:text/calendar;charset=utf-8,'+encodeURIComponent(ics)+'">Add to calendar ↓</a></article>';
  }).join('');
  if (focusedDownload) {
    const link = Array.from(grid.querySelectorAll('a[download]')).find(link => link.download === focusedDownload);
    link?.focus({preventScroll: true});
  }
}
let liveTimer;
function refreshLiveSections(eventFocus = focusedEventControl(), scrollPosition) {
  clearTimeout(liveTimer);
  const now = new Date(statusClock.now());
  updateStatus(now);
  renderEvents(now);
  if (scrollPosition !== undefined) window.scrollTo({top: scrollPosition, behavior: 'instant'});
  if (eventFocus) {
    const { control, area } = eventFocus;
    if (!control.isConnected || control.closest('[hidden]')) {
      let replacement;
      if (control.matches(stillArtworkInput)) {
        const eventId = control.closest('[data-event-id]').dataset.eventId;
        const card = [...area.querySelectorAll('.next-event:not([hidden])')]
          .find(candidate => candidate.dataset.eventId === eventId);
        replacement = card?.querySelector(stillArtworkInput) || card?.querySelector('h2 a');
      } else {
        replacement = [...area.querySelectorAll('a')].find(candidate =>
          candidate.href === control.href && candidate.className === control.className && !candidate.closest('[hidden]'));
      }
      if (replacement) replacement.focus({preventScroll: true});
      else $('#events-heading')?.focus();
    }
  }
  liveTimer = setTimeout(refreshLiveSections, 60000 - now.getTime() % 60000);
}
refreshLiveSections();
window.addEventListener('trunks:published-events', () => refreshLiveSections(null));

document.addEventListener('click', event => {
  const link = event.target.closest('a');
  const token = document.querySelector('meta[name="csrf-token"]');
  if (!link || !token) return;
  const action = link.classList.contains('directions') ? 'directions' : link.protocol === 'tel:' ? 'call' : '';
  if (action) navigator.sendBeacon('/activity/' + action, new URLSearchParams({csrf: token.content}));
});
