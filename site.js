for (const artwork of document.querySelectorAll('[data-event-artwork]')) {
  const image = artwork.querySelector('.event-poster');
  const fallback = artwork.querySelector('.event-artwork-fallback');
  const status = artwork.querySelector('[data-artwork-status]');
  const retry = artwork.querySelector('[data-artwork-retry]');
  const source = image.getAttribute('src');
  let timeout;
  function unavailable() {
    clearTimeout(timeout);
    image.hidden = true;
    fallback.hidden = false;
    status.textContent = 'Event artwork is unavailable. The event details below are still available.';
    retry.hidden = false;
  }
  function loaded() {
    clearTimeout(timeout);
    if (!image.naturalWidth) return unavailable();
    const hadFocus = document.activeElement === retry;
    image.hidden = false;
    fallback.hidden = true;
    retry.hidden = true;
    status.textContent = '';
    if (hadFocus) artwork.focus({preventScroll: true});
  }
  function waiting() {
    clearTimeout(timeout);
    timeout = setTimeout(unavailable, 12000);
  }
  image.addEventListener('load', loaded);
  image.addEventListener('error', unavailable);
  retry.addEventListener('click', () => {
    retry.hidden = true;
    status.textContent = 'Loading event artwork…';
    artwork.focus({preventScroll: true});
    const url = new URL(source, location.href);
    url.searchParams.set('artwork_retry', Date.now().toString());
    image.src = url.href;
    waiting();
  });
  if (image.complete) loaded();
  else waiting();
}

const countdown = document.querySelector('.countdown');
if (countdown) {
  const eventClock = window.venueClock || { now: Date.now, sync() {} };
  const start = Date.parse(countdown.dataset.start);
  const end = Date.parse(countdown.dataset.end);
  let countdownTimer;
  let syncing = false;
  function refreshCountdown() {
    clearTimeout(countdownTimer);
    const now = eventClock.now();
    const minutes = Math.ceil((start - now) / 60000);
    const hours = Math.ceil(minutes / 60);
    const label = now >= end ? 'This event has ended' :
      now >= start ? 'Happening now' :
      hours > 24 ? 'Starts in ' + Math.ceil(hours / 24) + ' days' :
      minutes === 1 ? 'Starts in 1 minute' :
      minutes <= 60 ? 'Starts in ' + minutes + ' minutes' : 'Starts in ' + hours + ' hours';
    if (countdown.textContent !== label) countdown.textContent = label;
    countdownTimer = setTimeout(refreshCountdown, 60000 - now % 60000);
  }

  async function syncCountdown() {
    if (syncing || document.visibilityState !== 'visible') return;
    syncing = true;
    try {
      const requestStartedAt = performance.now();
      const response = await fetch('/venue-time', {cache: 'no-store', signal: AbortSignal.timeout(5000)});
      if (response.ok) {
        const data = await response.json();
        eventClock.sync(data.server_time, requestStartedAt);
      }
    } catch {
      // Keep counting from the last available venue time while offline.
    } finally {
      syncing = false;
      refreshCountdown();
    }
  }

  window.addEventListener('focus', syncCountdown);
  window.addEventListener('online', syncCountdown);
  document.addEventListener('visibilitychange', syncCountdown);
  window.addEventListener('pageshow', event => { if (event.persisted) syncCountdown(); });
  window.setInterval(syncCountdown, 60000);
  refreshCountdown();
}

const happySpecials = document.querySelector('[data-happy-specials]');
if (happySpecials) {
  const times = document.querySelector('#happy-hour-times');
  const empty = document.querySelector('#happy-hour-empty');
  let previousOffers = JSON.stringify(JSON.parse(happySpecials.dataset.happySpecials));
  watchDrinkMenu(({menu, hours}) => {
    const dailyHours = clockHour(hours.opens, true) + ' to ' + clockHour(hours.ends, true) + ' Pacific';
    if (times.textContent !== dailyHours) times.textContent = dailyHours;
    const specials = menu['Happy Hour'];
    const offers = JSON.stringify(specials);
    if (offers === previousOffers) return;
    const rows = specials.map(([name, price]) => {
      const row = document.createElement('div');
      row.className = 'item';
      const label = document.createElement('span');
      label.textContent = name;
      const amount = document.createElement('strong');
      amount.textContent = price;
      row.append(label, amount);
      return row;
    });
    happySpecials.replaceChildren(...rows);
    empty.hidden = rows.length > 0;
    previousOffers = offers;
  });
}

const share = document.querySelector('[data-share]');
if (share && navigator.clipboard) {
  share.hidden = false;
  share.addEventListener('click', async () => {
    const status = document.querySelector('#share-status');
    try {
      await navigator.clipboard.writeText(share.dataset.share);
      status.textContent = 'Event link copied.';
    } catch {
      status.textContent = share.dataset.share;
    }
  });
}

const group = document.querySelector('[data-group-form]');
group?.addEventListener('input', () => {
  const csrf = group.elements.csrf.value;
  navigator.sendBeacon('/activity/group-start', new URLSearchParams({csrf}));
}, {once:true});

for (const poster of document.querySelectorAll('input[type="file"][data-max-bytes]')) {
  poster.addEventListener('change', () => {
    const tooLarge = poster.files[0]?.size > Number(poster.dataset.maxBytes);
    poster.setCustomValidity(tooLarge ? 'Choose an image up to 4 MB.' : '');
    if (tooLarge) poster.reportValidity();
  });
}

const normalizeSearch = value => value.normalize('NFKD').replace(/\p{M}/gu, '').toLowerCase();

const artworkLibrary = document.getElementById('staff-artwork-library');
function setupArtworkPicker(picker) {
  picker.append(artworkLibrary.content.cloneNode(true));
  const search = picker.querySelector('[data-artwork-search]');
  const category = picker.querySelector('[data-artwork-category]');
  const view = picker.querySelector('[data-artwork-view]');
  const count = picker.querySelector('[data-artwork-count]');
  const groups = picker.querySelectorAll('[data-artwork-group]');
  const preview = picker.querySelector('[data-artwork-preview]');
  const name = picker.querySelector('[data-artwork-name]');
  const pending = picker.querySelector('[data-artwork-pending]');
  const stored = picker.querySelector('input[name="art"]');
  const initial = stored.value;
  const options = [...picker.querySelectorAll('input[name="art_choice"]')];
  const initialRadio = options.find(radio => radio.value === initial);
  initialRadio.checked = true;
  initialRadio.closest('[data-artwork-option]').setAttribute('data-pick', '');
  const play = picker.querySelector('[data-play-art]');
  const playbackStatus = picker.querySelector('[data-artwork-playback-status]');
  const selectedRadio = () => picker.querySelector('input[name="art_choice"]:checked');
  function clearPlaybackStatus() {
    playbackStatus.hidden = true;
    playbackStatus.textContent = '';
  }
  function resetPlayback() {
    play.hidden = !selectedRadio().dataset.loop;
    play.textContent = 'Play preview';
    clearPlaybackStatus();
  }
  play.addEventListener('click', () => {
    const radio = selectedRadio();
    const playing = preview.getAttribute('src') === radio.dataset.loop;
    clearPlaybackStatus();
    preview.src = playing ? radio.closest('label').querySelector('img').src : radio.dataset.loop;
    play.textContent = playing ? 'Play preview' : 'Stop preview';
  });
  preview.addEventListener('error', () => {
    const radio = selectedRadio();
    if (!radio.dataset.loop || preview.getAttribute('src') !== radio.dataset.loop) return;
    preview.src = radio.closest('label').querySelector('img').src;
    resetPlayback();
    playbackStatus.hidden = false;
    playbackStatus.textContent = 'Animation couldn’t load. Select Play preview to try again.';
  });
  resetPlayback();

  function filterArtwork() {
    const terms = normalizeSearch(search.value.trim()).split(/\s+/).filter(Boolean);
    let total = 0;
    for (const group of groups) {
      const inCategory = !category.value || category.value === group.dataset.artworkGroup;
      let groupCount = 0;
      for (const family of group.querySelectorAll('[data-artwork-family]')) {
        let familyCount = 0;
        for (const option of family.querySelectorAll('[data-artwork-option]')) {
          const text = normalizeSearch(`${option.textContent} ${family.dataset.artworkFamily} ${group.dataset.artworkGroup}`);
          const inView = view.value === 'all' ||
            (view.value === 'motion' ? option.hasAttribute('data-motion') :
              terms.length > 0 || Boolean(category.value) || option.hasAttribute('data-pick'));
          const match = inCategory && inView && terms.every(term => text.includes(term));
          option.hidden = !match;
          familyCount += Number(match);
        }
        family.hidden = familyCount === 0;
        groupCount += familyCount;
      }
      group.hidden = groupCount === 0;
      total += groupCount;
    }
    const available = options.length;
    count.textContent = total
      ? `Showing ${total} of ${available} themes${view.value === 'picks' && !category.value && !terms.length ? ' · Choose All themes to browse everything.' : ''}`
      : 'No artwork matches. Try another search or category.';
  }

  picker.addEventListener('change', event => {
    const radio = event.target;
    if (!radio.matches('input[name="art_choice"]')) return;
    stored.value = radio.value;
    const option = radio.closest('[data-artwork-option]');
    const image = option.querySelector('img');
    name.textContent = option.querySelector('[data-artwork-label]').textContent;
    preview.hidden = !image;
    if (image) preview.src = image.src;
    else preview.removeAttribute('src');
    pending.hidden = radio.value === initial;
    resetPlayback();
  });
  search.addEventListener('input', filterArtwork);
  search.addEventListener('keydown', event => {
    if (event.key === 'Enter') event.preventDefault();
  });
  category.addEventListener('change', filterArtwork);
  view.addEventListener('change', filterArtwork);
  picker.querySelector('[data-artwork-filters]').hidden = false;
  count.hidden = false;
  filterArtwork();
}

if (artworkLibrary) {
  for (const picker of document.querySelectorAll('[data-artwork-picker]')) {
    const editor = picker.closest('details');
    function activate() {
      if (!editor.open) return;
      editor.removeEventListener('toggle', activate);
      setupArtworkPicker(picker);
    }
    editor.addEventListener('toggle', activate);
    activate();
  }
}

const staffFilters = document.querySelector('[data-staff-drink-filters]');
if (staffFilters) {
  const search = staffFilters.querySelector('[data-drink-search]');
  const category = staffFilters.querySelector('[data-drink-category]');
  const visibility = staffFilters.querySelector('[data-drink-visibility]');
  const count = staffFilters.querySelector('[data-drink-count]');
  const drinks = document.querySelectorAll('[data-staff-drink]');

  function filterStaffDrinks() {
    const terms = normalizeSearch(search.value.trim()).split(/\s+/).filter(Boolean);
    let matches = 0;
    for (const drink of drinks) {
      const name = normalizeSearch(drink.dataset.name);
      const show = terms.every(term => name.includes(term)) &&
        (!category.value || drink.dataset.category === category.value) &&
        (!visibility.value || drink.dataset.visibility === visibility.value);
      drink.hidden = !show;
      if (show) matches++;
    }
    count.textContent = matches ? `${matches} ${matches === 1 ? 'drink' : 'drinks'} · A–Z` : 'No drinks match these filters.';
  }

  search.addEventListener('input', filterStaffDrinks);
  category.addEventListener('change', filterStaffDrinks);
  visibility.addEventListener('change', filterStaffDrinks);
  filterStaffDrinks();
  staffFilters.hidden = false;
}

const editorError = document.querySelector('[data-editor-error]');
if (editorError) {
  window.addEventListener('load', () => editorError.focus(), { once: true });
}

const pageResult = document.querySelector('[data-result-param]');
if (pageResult) {
  const url = new URL(window.location.href);
  url.searchParams.delete(pageResult.dataset.resultParam);
  history.replaceState(history.state, '', url);
}
// One action saves and applies the selected happy-hour behavior.
const scheduleForm = document.querySelector('[data-happy-schedule]');
if (scheduleForm) {
  const start = scheduleForm.elements.opens;
  const end = scheduleForm.elements.ends;
  const update = () => {
    const mode = scheduleForm.elements.mode.value;
    const automatic = mode === 'schedule';
    scheduleForm.querySelector('[data-schedule-times]').hidden = !automatic;
    start.disabled = end.disabled = !automatic;
    const valid = !automatic || Number(end.value) > Number(start.value);
    end.setCustomValidity(valid ? '' : 'Choose an end time later than the start.');
    scheduleForm.querySelector('[data-hours-save]').disabled = !valid;
    scheduleForm.querySelector('[data-hours-preview]').textContent = automatic
      ? (valid ? 'Save to use ' + start.selectedOptions[0].textContent + '–' + end.selectedOptions[0].textContent + ' every day, Pacific time. This replaces any temporary on/off setting.' : 'Choose an end time later than the start.')
      : (mode === 'on' ? 'Save to show Happy Hour while the bar is open until closing. ' : 'Save to turn Happy Hour off until closing. ') + 'Your daily hours resume afterward.';
  };
  scheduleForm.addEventListener('change', update);
  update();
}
