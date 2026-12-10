const clockHour = (hour, minutes = false) => {
  const whole = Math.floor(hour);
  const minute = Math.round((hour - whole) * 60);
  return (whole % 12 || 12) + (minutes || minute ? ':' + String(minute).padStart(2, '0') : '') +
    (whole % 24 < 12 ? ' AM' : ' PM');
};
function watchDrinkMenu() {}
