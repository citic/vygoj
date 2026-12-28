// The load of the judge in the last hour, in the footer of the pages of the logged users: a column
// of pixels per minute, as the monitors of processors (load_chart of base.html, load_summary() of
// src/backend_samples.py). site.js shows it with each status of the judge
import _ from './i18n.js';

// Height of the chart, in the units of its viewBox, which has a unit of width per minute
const HEIGHT = 20;

// The path of the columns of the load of some minutes, a pixel wide each one, from their
// percentages, null without samples, whose bottom is at the given height, which is the one of 100%
export function columnsPath(values, height) {
  return values.map((value, minute) => {
    const top = Math.round((value / 100) * height);
    return top > 0 ? `M${minute},${height}v${-top}h1v${top}z` : '';
  }).join('');
}

export default class LoadChart {
  // image: the SVG element, with an empty path
  constructor(image) {
    this.image = image; // SVGSVGElement
    this.path = image.querySelector('path'); // SVGPathElement
    this.title = image.querySelector('title'); // SVGTitleElement
  }

  // Draw the load, an object with the percentage of each minute from the oldest one (values), null
  // without samples, and how many of its backends (count) do not answer (down). An idle judge
  // draws nothing, so the chart is almost black
  show({ values, down, count }) {
    this.path.setAttribute('d', columnsPath(values, HEIGHT));
    // The chart blinks while a backend is down (site.css)
    this.image.toggleAttribute('data-down', down > 0);
    this.title.textContent = LoadChart.description(values.at(-1), down, count);
  }

  // The text of the chart, for its tooltip and for who cannot see it: the load now, null if no
  // backend answered, and the backends that are down
  static description(load, down, count) {
    const texts = [load === null
      ? _('Load of the judge in the last hour')
      : _('Load of the judge in the last hour, now %(load)s', { load: `${load}%` })];
    if (down > 0) {
      texts.push(_('No answer from %(down)s of %(count)s backends', { down, count }));
    }
    return texts.join('. ');
  }
}
