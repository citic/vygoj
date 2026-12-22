// The separators at the edges of the headers of a table that set the widths of its columns: the
// table of the progress of a section (section/progress-table.js), and the ones whose columns the
// user hides and resizes (table-columns.js). They are dragged with the pointer or moved with the
// arrow keys, Shift for bigger steps, Home, and End. Their styles are in courses.css (.resizer)
import _ from './i18n.js';

// Steps of the arrow keys, in em of the table, and with Shift
const KEY_STEP = 0.5;
const BIG_KEY_STEP = 4;

// A separator that sets the width of the columns of the given name, of the given label for
// assistive technologies. It goes at the end of the header of its column, or at its start (edge)
// in a table as wide as the page, where the end of the last columns does not move. Without
// focusable, the Tab key skips it, e.g. when several separators set the same width
export function columnResizer(column, label, { focusable = true, edge = 'end' } = {}) {
  const resizer = document.createElement('span');
  resizer.className = 'resizer';
  resizer.role = 'separator';
  resizer.ariaOrientation = 'vertical';
  resizer.dataset.column = column;
  resizer.dataset.edge = edge;
  resizer.tabIndex = focusable ? 0 : -1;
  resizer.title = _('Drag to resize the columns');
  resizer.ariaLabel = label;
  return resizer;
}

// Tells assistive technologies the width of the columns of the given name, and its bounds, in
// the separators of the table that set it
export function tellWidth(table, column, { min, max, width }) {
  table.querySelectorAll('.resizer').forEach((resizer) => {
    if (resizer.dataset.column === column) {
      resizer.ariaValueMin = String(Math.round(min));
      resizer.ariaValueMax = String(Math.round(max));
      resizer.ariaValueNow = String(Math.round(width));
    }
  });
}

// 1 if a move to the right makes the columns of the separator wider, or -1 if it makes them
// narrower: the ones of a separator at their start, or in a page from right to left
function growth(resizer) {
  const rightToLeft = window.getComputedStyle(resizer).direction === 'rtl';
  return (resizer.dataset.edge === 'start') === rightToLeft ? 1 : -1;
}

// Makes the separators of the table work, also the ones added later: width(column) gives the
// width of the columns of a name in pixels, resize(column, width) sets it within its bounds (any
// number, also Infinity), and save() keeps the widths when the user ends a change
export function setupResizers(table, { width, resize, save }) {
  // The separator follows the pointer while it is dragged
  table.addEventListener('pointerdown', (event) => {
    const resizer = event.target.closest('.resizer');
    if (!resizer || event.button !== 0) {
      return;
    }
    event.preventDefault();
    const { column } = resizer.dataset;
    resizer.setPointerCapture(event.pointerId);
    resizer.dataset.dragging = 'true';
    const direction = growth(resizer);
    const start = { x: event.clientX, width: width(column) };
    const move = (moved) => {
      resize(column, start.width + direction * (moved.clientX - start.x));
    };
    const end = () => {
      resizer.removeEventListener('pointermove', move);
      delete resizer.dataset.dragging;
      save();
    };
    resizer.addEventListener('pointermove', move);
    resizer.addEventListener('lostpointercapture', end, { once: true });
  });
  // The arrows move a focused separator, and Home and End make its columns the narrowest and the
  // widest
  table.addEventListener('keydown', (event) => {
    const resizer = event.target.closest('.resizer');
    if (!resizer) {
      return;
    }
    const { column } = resizer.dataset;
    const em = parseFloat(window.getComputedStyle(table).fontSize) || 16;
    const step = (event.shiftKey ? BIG_KEY_STEP : KEY_STEP) * em * growth(resizer);
    const current = width(column);
    const widths = {
      ArrowRight: current + step, ArrowLeft: current - step, Home: 0, End: Infinity,
    };
    if (Object.hasOwn(widths, event.key)) {
      event.preventDefault();
      resize(column, widths[event.key]);
      save();
    }
  });
}
