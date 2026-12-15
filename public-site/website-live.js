// Published website settings. The checked-in HTML remains readable if this feed fails.
(() => {
  const sections = ['menu', 'happy_hour', 'photos', 'events'];
  async function load(section) {
    const response = await fetch('/api/website/' + section, {
      // The free staff service may need time to wake after an idle period.
      cache: 'no-store', signal: AbortSignal.timeout(45000),
    });
    if (!response.ok) return;
    const data = await response.json();
    if (data.section !== section || !Number.isSafeInteger(data.version) || data.version < 1 ||
        !data.content || typeof data.content !== 'object') return;
    return data.content;
  }
  function applyMenu(content) {
    if (!Array.isArray(content.items)) return;
    const grouped = {};
    for (const item of content.items) {
      if (!item.visible || typeof item.name !== 'string' || typeof item.category !== 'string') continue;
      (grouped[item.category] ||= []).push([item.name, '']);
    }
    window.dispatchEvent(new CustomEvent('trunks:published-menu', {detail: grouped}));
    const specials = document.querySelector('[data-happy-specials]');
    if (specials) {
      const rows = (grouped['Happy Hour'] || []).map(([name]) => {
        const row = document.createElement('div');
        row.className = 'item';
        const label = document.createElement('span');
        label.textContent = name;
        row.append(label);
        return row;
      });
      specials.replaceChildren(...rows);
      const empty = document.querySelector('#happy-hour-empty');
      if (empty) empty.hidden = rows.length > 0;
    }
  }
  function applyHappyHour(content) {
    if (!/^\d{2}:\d{2}$/.test(content.opens) || !/^\d{2}:\d{2}$/.test(content.ends)) return;
    window.dispatchEvent(new CustomEvent('trunks:published-happy-hour', {detail: content}));
    const target = document.querySelector('#happy-hour-times');
    if (target) {
      const display = value => new Date('2000-01-01T' + value + ':00').toLocaleTimeString('en-US', {
        hour: 'numeric', minute: '2-digit', hour12: true,
      });
      target.textContent = display(content.opens) + ' to ' + display(content.ends) + ' Pacific';
    }
  }
  function applyPhotos(content) {
    if (!Array.isArray(content.ids)) return;
    const order = new Map(content.ids.map((id, index) => [id, index]));
    for (const grid of document.querySelectorAll('.night-gallery-grid, .night-photo-grid')) {
      const links = [...grid.querySelectorAll('[data-night-photo]:not([data-gallery-addition])')];
      for (const link of links) {
        const id = /\/(mtg\d+)-(?:large|small)\.webp$/.exec(new URL(link.href).pathname)?.[1];
        link.hidden = !order.has(id);
      }
      links.sort((a, b) => {
        const id = link => /\/(mtg\d+)-(?:large|small)\.webp$/.exec(new URL(link.href).pathname)?.[1];
        return (order.get(id(a)) ?? 999) - (order.get(id(b)) ?? 999);
      }).forEach(link => grid.append(link));
    }
  }
  function applyEvents(content) {
    if (!Array.isArray(content.items)) return;
    const entries = content.items.filter(item => item.visible && /^[1-9][0-9]*$/.test(item.id) &&
      typeof item.title === 'string' && Number.isFinite(Date.parse(item.starts_at)) &&
      Number.isFinite(Date.parse(item.ends_at)))
      .sort((a, b) => Date.parse(a.starts_at) - Date.parse(b.starts_at));
    const lineup = () => {
      const list = document.createElement('ul');
      list.className = 'lineup';
      for (const item of entries) {
        const start = new Date(item.starts_at);
        const date = new Intl.DateTimeFormat('en-US', {
          timeZone: 'America/Los_Angeles', month: 'short', day: 'numeric',
          year: 'numeric', hour: 'numeric', minute: '2-digit',
        }).formatToParts(start);
        const part = type => date.find(value => value.type === type)?.value || '';
        const row = document.createElement('li');
        const link = document.createElement('a');
        link.href = '/events/' + item.id;
        const time = document.createElement('time');
        time.className = 'lineup-date'; time.dateTime = item.starts_at;
        const month = document.createElement('span'); month.textContent = part('month');
        const day = document.createElement('b'); day.textContent = part('day');
        time.append(month, day);
        const title = document.createElement('div'); title.className = 'lineup-title';
        const heading = document.createElement('h3'); heading.textContent = item.title;
        title.append(heading);
        const when = document.createElement('span'); when.className = 'lineup-time';
        when.textContent = part('year') + ' · ' + part('hour') + ':' + part('minute') + ' ' + part('dayPeriod') + ' PT';
        const arrow = document.createElement('span'); arrow.className = 'lineup-arrow';
        arrow.setAttribute('aria-hidden', 'true'); arrow.textContent = '↗';
        link.append(time, title, when, arrow); row.append(link); list.append(row);
      }
      return list;
    };
    const eventsPageList = document.querySelector('main.desk > .lineup');
    if (eventsPageList) eventsPageList.replaceWith(lineup());
    const homeList = document.querySelector('#home-lineup');
    if (homeList) homeList.replaceChildren(lineup());
    const spotlight = document.querySelector('#next-events');
    if (spotlight) {
      spotlight.replaceChildren();
      const ordered = [...entries].sort((a, b) => Number(b.featured) - Number(a.featured) ||
        Date.parse(a.starts_at) - Date.parse(b.starts_at));
      for (const item of ordered) {
        const card = document.createElement('section');
        card.className = 'wrap next-event art-' + item.art + ' ' + (item.scene || item.art + '-scene');
        card.dataset.eventId = item.id;
        card.dataset.start = item.starts_at;
        card.dataset.end = item.ends_at;
        card.hidden = true;
        const content = document.createElement('div');
        const label = document.createElement('small'); label.className = 'event-label';
        label.textContent = 'Up next';
        const heading = document.createElement('h2');
        const link = document.createElement('a'); link.href = '/events/' + item.id;
        link.textContent = item.title;
        heading.append(link);
        const date = document.createElement('time'); date.dateTime = item.starts_at;
        date.textContent = new Intl.DateTimeFormat('en-US', {
          timeZone: 'America/Los_Angeles', dateStyle: 'medium', timeStyle: 'short',
        }).format(new Date(item.starts_at)) + ' Pacific';
        content.append(label, heading, date);
        const action = document.createElement('a'); action.className = 'btn';
        action.href = '/events/' + item.id; action.textContent = 'Event details →';
        card.append(content, action); spotlight.append(card);
      }
    }
    window.specialDates = entries.map(item => item.starts_at);
    window.dispatchEvent(new CustomEvent('trunks:published-events'));
  }
  window.addEventListener('DOMContentLoaded', () => Promise.allSettled(sections.map(load)).then(results => {
    for (let i = 0; i < sections.length; i++) {
      if (results[i].status !== 'fulfilled' || !results[i].value) continue;
      try {
        if (sections[i] === 'menu') applyMenu(results[i].value);
        if (sections[i] === 'happy_hour') applyHappyHour(results[i].value);
        if (sections[i] === 'photos') applyPhotos(results[i].value);
        if (sections[i] === 'events') applyEvents(results[i].value);
      } catch {
        // Preserve checked-in content if a published section is malformed.
      }
    }
  }));
})();
