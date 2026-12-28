// The charts of the load of the backends in the monitor (monitor_macros.html): one per day,
// with a column of pixels per minute, as the chart of the footer (load-chart.js),
// and the text of the minute under the pointer
import _ from '../i18n.js';
import { columnsPath } from '../load-chart.js';

// Minutes of each piece of a chart, which is a pixel wide per minute
const PIECE = 180;
// Height of the columns, in the units of the charts. The marks of the minutes without answer are
// below them
const HEIGHT = 30;
// Distance in pixels between the pointer and its text, and between the text and the window's edge
const TIP_DISTANCE = 14;
const TIP_MARGIN = 4;

// The numbers of an attribute of a chart, separated by commas, null for the empty ones
function numbers(text) {
  return text === '' ? [] : text.split(',').map((value) => (value === '' ? null : Number(value)));
}

// Draw the charts inside the element
export function drawDays(element) {
  element.querySelectorAll('.day_chart').forEach((chart) => {
    const values = numbers(chart.dataset.values);
    const missed = numbers(chart.dataset.missed);
    chart.querySelectorAll('svg').forEach((piece, index) => {
      const start = index * PIECE;
      piece.querySelector('.load')
        .setAttribute('d', columnsPath(values.slice(start, start + PIECE), HEIGHT));
      piece.querySelector('.missed').setAttribute('d', missed
        .filter((minute) => minute >= start && minute < start + PIECE)
        .map((minute) => `M${minute - start},${HEIGHT + 1}h1v3h-1z`).join(''));
    });
  });
}

// The text of a minute of a chart, with the hours from 00 to 23 as over the charts, e.g.
// Sun, Dec 27, 15:42: 57%
function minuteText(chart, minute) {
  const time = [Math.floor(minute / 60), minute % 60]
    .map((number) => String(number).padStart(2, '0')).join(':');
  const load = numbers(chart.dataset.values)[minute] ?? null;
  const missed = numbers(chart.dataset.missed).includes(minute);
  const texts = [load === null ? null : `${load}%`, missed ? _('No answer') : null]
    .filter((text) => text !== null);
  return `${chart.dataset.name}, ${time}: ${texts.join(', ') || _('No samples')}`;
}

// Show the text of the minute under the pointer beside it, while it is over a chart. A finger shows
// it while it touches the chart
export function setupMinuteTip(container, tip) {
  const show = (event) => {
    const piece = event.target.closest('.day_chart svg');
    tip.hidden = !piece;
    if (!piece) {
      return;
    }
    const chart = piece.closest('.day_chart');
    const { left, width } = piece.getBoundingClientRect();
    const column = Math.floor(((event.clientX - left) / width) * PIECE);
    const start = [...chart.querySelectorAll('svg')].indexOf(piece) * PIECE;
    tip.textContent = minuteText(chart, start + Math.min(Math.max(column, 0), PIECE - 1));
    // Inside the window
    const { clientWidth, clientHeight } = document.documentElement;
    const right = clientWidth - tip.offsetWidth - TIP_MARGIN;
    const bottom = clientHeight - tip.offsetHeight - TIP_MARGIN;
    tip.style.left = `${Math.min(event.clientX + TIP_DISTANCE, right)}px`;
    tip.style.top = `${Math.min(event.clientY + TIP_DISTANCE, bottom)}px`;
  };
  container.addEventListener('pointermove', show);
  container.addEventListener('pointerdown', show);
  container.addEventListener('pointerleave', () => {
    tip.hidden = true;
  });
}
