// The arrows between the courses of the grid of a study plan (curriculum-grid.js), from each
// requisite and corequisite to the course that needs it, which the boxes tell by their ids
// (data-requisites and data-corequisites). They go from term to term through the gaps between the
// boxes, so no box covers them, and the ones of the course under the pointer, or with the focus,
// stand out. The electives, whose many requisites would cover the page with arrows, and the narrow
// pages, which list the courses, show them as text instead (curriculum.css). See "Requisites" in
// design/readme.adoc

const SVG = 'http://www.w3.org/2000/svg';
// Pixels of the head of an arrow, from its tip, and half of its width
const HEAD_LENGTH = 7;
const HEAD_WIDTH = 4;
// Pixels between two arrows that go through the same gap, and from them to the boxes beside it
const LANE = 2.5;
// Pixels that the arrows between courses of the same term go below their boxes
const ARC_HEIGHT = 26;

export default class RequisiteArrows {
  // The section of the page with the curriculum, HTMLElement, and its grid, which the server
  // answers again after each change
  section;

  grid;

  // The image with the arrows, SVGElement
  image;

  // Draws the arrows again when the size of the grid changes, ResizeObserver
  observer = new ResizeObserver(() => this.draw());

  // The x where the arrows go through each free space of the terms, by its key: Map<string,
  // number[]>
  lanes;

  constructor(section) {
    this.section = section;
    ['pointerover', 'pointerout', 'focusin', 'focusout'].forEach((type) => {
      section.addEventListener(type, () => this.highlight());
    });
  }

  // Shows the arrows of the grid that the section has now
  setup() {
    this.grid = this.section.querySelector('.plan_grid');
    this.image = document.createElementNS(SVG, 'svg');
    this.image.classList.add('arrows');
    // The titles of the boxes tell the requisites
    this.image.setAttribute('aria-hidden', true);
    this.grid.append(this.image);
    this.observer.disconnect();
    // It also calls the function now
    this.observer.observe(this.grid);
  }

  // Returns the links between the courses, { from, to: HTMLElement, kind: string, isMutual, isLate:
  // boolean }[]. Two corequisites of each other share a link, whose arrow has two heads
  links() {
    const links = new Map();
    this.grid.querySelectorAll('.course').forEach((to) => {
      const late = to.dataset.late.split(' ');
      // The boxes of a page with two grids have ids that start with other names
      const prefix = to.id.slice(0, to.id.lastIndexOf('_') + 1);
      ['requisites', 'corequisites'].forEach((kind) => {
        to.dataset[kind].split(' ').filter(Boolean).forEach((id) => {
          const from = document.getElementById(`${prefix}${id}`);
          const other = links.get(`${kind} ${to.id} ${from?.id}`);
          if (other && kind === 'corequisites') {
            other.isMutual = true;
          } else if (from) {
            links.set(`${kind} ${from.id} ${to.id}`, {
              from, to, kind, isMutual: false, isLate: late.includes(id),
            });
          }
        });
      });
    });
    return [...links.values()];
  }

  // Draws the arrows of the links between courses of the terms in the places of their boxes
  draw() {
    this.image.replaceChildren();
    if (getComputedStyle(this.image).display === 'none') {
      return;
    }
    const origin = this.grid.getBoundingClientRect();
    const rows = [...this.grid.querySelectorAll('.plan_term:not(.electives) > .courses')]
      .map((row) => RequisiteArrows.measure(row, origin));
    const boxes = new Map(rows.flatMap(({ courses }, index) => courses
      .map((course) => [course.element, { ...course, row: index }])));
    this.lanes = new Map();
    const arrows = this.links()
      .map((link) => ({ ...link, start: boxes.get(link.from), end: boxes.get(link.to) }))
      .filter(({ start, end }) => start && end);
    RequisiteArrows.spread(arrows);
    arrows.forEach((arrow) => this.image.append(this.drawArrow(arrow, rows)));
    this.highlight();
  }

  // Returns the place of a term in the image, with the ones of its courses: { top, bottom, left,
  // right, courses: { element, left, right }[] }
  static measure(row, origin) {
    const place = (element) => {
      const rect = element.getBoundingClientRect();
      return {
        element,
        left: rect.left - origin.left,
        right: rect.right - origin.left,
        top: rect.top - origin.top,
        bottom: rect.bottom - origin.top,
      };
    };
    return { ...place(row), courses: [...row.children].map(place) };
  }

  // Gives each arrow the x of its ends (x1, x2), spread along the sides of the boxes, in the order
  // of the courses at the other ends, so they cross less
  static spread(arrows) {
    const sides = new Map();
    const middle = ({ left, right }) => (left + right) / 2;
    const add = (arrow, name, box, other) => {
      // The arrows between terms leave and arrive by the sides that face each other
      const side = `${box.element.id} ${other.row < box.row ? 'top' : 'bottom'}`;
      sides.set(side, [...sides.get(side) ?? [], {
        arrow, name, box, x: middle(other),
      }]);
    };
    arrows.forEach((arrow) => {
      add(arrow, 'x1', arrow.start, arrow.end);
      add(arrow, 'x2', arrow.end, arrow.start);
    });
    sides.forEach((ends) => {
      ends.sort((one, other) => one.x - other.x);
      ends.forEach(({ arrow, name, box }, index) => {
        const { left, right } = box;
        arrow[name] = left + ((right - left) * (index + 1)) / (ends.length + 1);
      });
    });
  }

  // Returns the SVG element of an arrow, whose line goes through the terms between its courses
  drawArrow(arrow, rows) {
    const {
      start, end, x1, x2, kind, isMutual, isLate,
    } = arrow;
    // Down, up, or 0 between courses of the same term
    const way = Math.sign(end.row - start.row);
    const y1 = way < 0 ? rows[start.row].top : rows[start.row].bottom;
    const y2 = way > 0 ? rows[end.row].top : rows[end.row].bottom;
    // Where the heads point to, and where the line ends, inside them
    const heading = way < 0 ? -1 : way || -1;
    const last = y2 - heading * (HEAD_LENGTH - 1);
    const first = isMutual ? y1 + (way || 1) * (HEAD_LENGTH - 1) : y1;
    let path = `M ${x1} ${first}`;
    if (way === 0) {
      path += ` C ${x1} ${y1 + ARC_HEIGHT} ${x2} ${y1 + ARC_HEIGHT} ${x2} ${last}`;
    } else {
      let [x, y] = [x1, first];
      const curveTo = (nextX, nextY) => {
        const middle = (y + nextY) / 2;
        path += ` C ${x} ${middle} ${nextX} ${middle} ${nextX} ${nextY}`;
      };
      for (let index = start.row + way; index !== end.row; index += way) {
        const row = rows[index];
        const share = (index - start.row) / (end.row - start.row);
        const lane = this.laneAt(row, index, x1 + (x2 - x1) * share);
        const [near, far] = way > 0 ? [row.top, row.bottom] : [row.bottom, row.top];
        curveTo(lane, near);
        path += ` V ${far}`;
        [x, y] = [lane, far];
      }
      curveTo(x2, last);
    }
    const group = document.createElementNS(SVG, 'g');
    Object.assign(group.dataset, { from: arrow.from.id, to: arrow.to.id, kind });
    if (isLate) {
      group.dataset.late = '';
    }
    group.append(RequisiteArrows.path('line', path));
    group.append(RequisiteArrows.head(x2, y2, heading));
    if (isMutual) {
      group.append(RequisiteArrows.head(x1, y1, way === 0 ? -1 : -way));
    }
    return group;
  }

  // Returns the x where an arrow goes through a term, the nearest one to the given x in the spaces
  // between its boxes, or beside them, where no other arrow goes
  laneAt({ left, right, courses }, index, x) {
    const edges = [left - 2 * LANE, ...courses.flatMap((box) => [box.left, box.right]),
      Math.max(right, courses.at(-1)?.right ?? 0) + 2 * LANE];
    const spaces = [];
    for (let edge = 0; edge < edges.length; edge += 2) {
      const [from, to] = [edges[edge] + LANE / 2, edges[edge + 1] - LANE / 2];
      if (from <= to) {
        spaces.push({ key: `${index} ${edge}`, from, to });
      }
    }
    const nearest = ({ from, to }) => Math.min(Math.max(x, from), to);
    const space = spaces.reduce((best, other) => (
      Math.abs(nearest(other) - x) < Math.abs(nearest(best) - x) ? other : best));
    const taken = this.lanes.get(space.key) ?? [];
    const isFree = (lane) => taken.every((other) => Math.abs(other - lane) >= LANE - 0.01);
    const wanted = nearest(space);
    let lane = wanted;
    // The steps end where the space does. If it is full, the arrows share their lanes
    for (let step = 1; !isFree(lane) && step * LANE <= space.to - space.from; step += 1) {
      lane = [wanted + step * LANE, wanted - step * LANE]
        .find((other) => other >= space.from && other <= space.to && isFree(other)) ?? wanted;
    }
    this.lanes.set(space.key, [...taken, lane]);
    return lane;
  }

  // Returns a path of the image, with the class of its role
  static path(name, d) {
    const path = document.createElementNS(SVG, 'path');
    path.classList.add(name);
    path.setAttribute('d', d);
    return path;
  }

  // Returns the head of an arrow whose tip is at the point, heading down (1) or up (-1)
  static head(x, y, heading) {
    const back = y - heading * HEAD_LENGTH;
    return RequisiteArrows.path('head', `M ${x} ${y} L ${x - HEAD_WIDTH} ${back} H ${x + HEAD_WIDTH} Z`);
  }

  // Marks the arrows of the course under the pointer, or else the one with the focus, and the
  // courses that it is linked to (data-linked: its requisites, or the ones that need it)
  highlight() {
    const course = this.grid.querySelector('.course:hover')
      ?? document.activeElement?.closest('.course');
    this.grid.querySelectorAll('[data-linked]').forEach((element) => {
      delete element.dataset.linked;
    });
    delete this.image.dataset.active;
    if (!course || !this.grid.contains(course)) {
      return;
    }
    this.links().filter(({ from, to }) => from === course || to === course)
      .forEach(({ from, to }) => { (from === course ? to : from).dataset.linked = ''; });
    const arrows = [...this.image.children]
      .filter(({ dataset }) => [dataset.from, dataset.to].includes(course.id));
    arrows.forEach((arrow) => { arrow.dataset.linked = ''; });
    if (arrows.length > 0) {
      this.image.dataset.active = '';
      // Over the other ones
      this.image.append(...arrows);
    }
  }
}
