const clockHour = (hour, minutes = false) => (hour % 12 || 12) + (minutes ? ':00' : '') + (hour % 24 < 12 ? ' AM' : ' PM');
function watchDrinkMenu() {}
