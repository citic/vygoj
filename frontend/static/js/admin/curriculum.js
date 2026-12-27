import FloatingForm from '../floating-form.js';
import CourseSearch from './course-search.js';
import RequisiteArrows from './requisite-arrows.js';
import TeachingUnit from './teaching-unit.js';

// Least credits that the width of a box has, so the name of a course without credits fits
const MIN_WIDTH = 1.5;
// Pixels that the pointer moves with a box before it is dragged, not pressed
const DRAG_DISTANCE = 6;
// Terms and places that each arrow key moves the box of the focus, with Shift
const KEY_MOVES = {
  ArrowUp: [-1, 0], ArrowDown: [1, 0], ArrowLeft: [0, -1], ArrowRight: [0, 1],
};

// The curriculum of a study plan (curriculum_macros.html): a row per term with the boxes of its
// courses, as wide as their credits, in the color of the unit that teaches them. A box opens the
// form of its course, and the user moves it to another place by dragging it, or with Shift and the
// arrow keys. The server answers the whole curriculum again after each change. The boxes are
// dragged with the events of the pointer, because Firefox does not drag buttons (the draggable
// attribute)
export default class Curriculum {
  // The section of the page with the curriculum, HTMLElement, and the form that is open
  section;

  form;

  // The arrows between the courses, RequisiteArrows
  arrows;

  // The box that the pointer drags, or null: { box: HTMLElement, x, y: where it was pressed,
  // isMoving: whether it moved enough, place: { term: HTMLElement, position: number } | null }
  drag = null;

  // Whether a move is on its way to the server, so another one waits for the new places
  isSaving = false;

  constructor(section) {
    this.section = section;
    this.arrows = new RequisiteArrows(section);
    const { csrfToken } = section.closest('[data-csrf-token]').dataset;
    this.form = new FloatingForm(
      csrfToken,
      (html, button) => this.replace(html, button),
      (form) => this.setupForm(form),
    );
  }

  // Makes the fields of the code and unit of the form of a course find them in the server
  setupForm(form) {
    const { searchUrl, unitsUrl, prefixes } = this.section.dataset;
    const unit = new TeachingUnit(form, unitsUrl, JSON.parse(prefixes));
    unit.start();
    new CourseSearch(form.elements.code, searchUrl, unit).start();
  }

  start() {
    this.section.addEventListener('click', (event) => {
      const button = event.target.closest('.open_form');
      if (button) {
        this.form.open(button);
      }
    });
    this.section.addEventListener('keydown', (event) => this.pressKey(event));
    this.section.addEventListener('pointerdown', (event) => this.press(event));
    this.section.querySelector('.hint').hidden = false;
    this.setup();
  }

  // Prepares the curriculum: the widths of the boxes, in the scale of the term with the most
  // credits, their colors, the arrows between them, and the buttons that add courses, which do
  // nothing without this script
  setup() {
    const widthOf = (box) => Math.max(box.dataset.credits, MIN_WIDTH);
    const totals = [...this.section.querySelectorAll('.plan_term')].map((term) => {
      const widths = [...term.querySelectorAll('.course')].map((box) => {
        box.style.setProperty('--width', widthOf(box));
        return widthOf(box);
      });
      return widths.reduce((sum, width) => sum + width, 0);
    });
    this.section.querySelector('.terms').style.setProperty('--total', Math.max(...totals, 1));
    this.colorUnits();
    this.section.querySelectorAll('.open_form').forEach((button) => { button.hidden = false; });
    this.arrows.setup();
  }

  // Gives each unit that teaches courses a color of the palette of curriculum.css (data-color): the
  // first one to the unit of the plan, and the next ones to the others, in the order in which they
  // entered the plan (the ids of their courses), so moving or adding courses does not change them.
  // The units after the last color stay in gray
  colorUnits() {
    const idOf = ({ id }) => Number(id.replace('plan_course_', ''));
    const courses = [...this.section.querySelectorAll('.course')]
      .sort((one, other) => idOf(one) - idOf(other));
    const { ownUnit } = this.section.querySelector('.plan_grid').dataset;
    const units = [...new Set([ownUnit, ...courses.map(({ dataset }) => dataset.unit)])];
    this.section.querySelectorAll('[data-unit]').forEach((element) => {
      element.dataset.color = units.indexOf(element.dataset.unit);
    });
  }

  // Puts the curriculum that the server answered in the place of the current one, and gives the
  // focus to the box that changed or is new, or else to the button that added or the first one
  replace(html, button) {
    const ids = [...this.section.querySelectorAll('.course')].map((box) => box.id);
    const { id } = button.parentElement;
    const { term } = button.closest('.plan_term').dataset;
    // The parser runs no scripts, and the server wrote the fragment with a template
    const grid = new DOMParser().parseFromString(html, 'text/html').querySelector('.plan_grid');
    this.section.querySelector('.plan_grid').replaceWith(document.adoptNode(grid));
    this.setup();
    const added = [...this.section.querySelectorAll('.course')]
      .find((box) => !ids.includes(box.id));
    const box = added ?? (id && document.getElementById(id));
    (box?.querySelector('.box') ?? this.section.querySelector(
      `.plan_term[data-term="${CSS.escape(term)}"] .add .open_form, .add .open_form`,
    ))?.focus();
  }

  // Moves -----------------------------------------------------------------------------------------

  // Moves the box of the focus with Shift and the arrow keys. The form of the box has its own keys
  pressKey(event) {
    const move = event.shiftKey && event.target.matches('.course > .box') && KEY_MOVES[event.key];
    if (!move) {
      return;
    }
    event.preventDefault();
    const box = event.target.parentElement;
    const [terms, places] = move;
    const boxes = [...box.parentElement.children];
    const row = box.closest('.plan_term');
    const term = [row.previousElementSibling, row, row.nextElementSibling][terms + 1];
    const position = boxes.indexOf(box) + places;
    if (term && position >= 0 && position < boxes.length) {
      this.move(box, { term, position });
    }
  }

  // Starts to drag a box with the mouse or a pen. Touches scroll the page
  press(event) {
    const box = event.target.closest('.course');
    if (event.button !== 0 || event.pointerType === 'touch' || !event.target.closest('.box')
      || this.isSaving) {
      return;
    }
    this.drag = {
      box, x: event.clientX, y: event.clientY, isMoving: false, place: null,
    };
    const controller = new AbortController();
    const { signal } = controller;
    const stop = (isDropped) => {
      controller.abort();
      this.drop(isDropped);
    };
    document.addEventListener('pointermove', (moved) => this.dragTo(moved), { signal });
    document.addEventListener('pointerup', () => stop(true), { signal });
    document.addEventListener('pointercancel', () => stop(false), { signal });
    document.addEventListener('keydown', (pressed) => {
      if (pressed.key === 'Escape') {
        stop(false);
      }
    }, { signal });
  }

  // The box follows the pointer, and a mark shows where it would go
  dragTo({ clientX, clientY }) {
    const { drag } = this;
    const [x, y] = [clientX - drag.x, clientY - drag.y];
    if (!drag.isMoving && Math.hypot(x, y) < DRAG_DISTANCE) {
      return;
    }
    if (!drag.isMoving) {
      drag.isMoving = true;
      this.form.close();
      drag.box.dataset.dragged = '';
      window.getSelection().removeAllRanges();
    }
    drag.box.style.setProperty('--x', `${x}px`);
    drag.box.style.setProperty('--y', `${y}px`);
    this.unmark();
    drag.place = this.placeAt(clientX, clientY);
    if (drag.place) {
      const { term, position } = drag.place;
      const others = Curriculum.others(term, drag.box);
      if (position < others.length) {
        others[position].dataset.drop = 'before';
      } else {
        (others.at(-1) ?? term.querySelector('.courses')).dataset.drop = 'after';
      }
    }
  }

  // Returns the boxes of a term but the given one, HTMLElement[]
  static others(term, box) {
    return [...term.querySelectorAll('.course')].filter((other) => other !== box);
  }

  // Returns the place at the point of the window, before the first box whose middle is after it, or
  // null out of the terms. The list of narrow pages has the boxes one below the other
  placeAt(x, y) {
    const term = document.elementsFromPoint(x, y).map((element) => element.closest('.plan_term'))
      .find((element) => element && this.section.contains(element));
    if (!term) {
      return null;
    }
    const isList = getComputedStyle(term.querySelector('.courses')).flexDirection === 'column';
    const others = Curriculum.others(term, this.drag.box);
    const position = others.findIndex((box) => {
      const {
        left, top, width, height,
      } = box.getBoundingClientRect();
      return isList ? y < top + height / 2 : x < left + width / 2;
    });
    return { term, position: position < 0 ? others.length : position };
  }

  unmark() {
    this.section.querySelectorAll('[data-drop]').forEach((element) => {
      delete element.dataset.drop;
    });
  }

  // Ends the drag: moves the box to the place of the mark, or leaves it where it was
  drop(isDropped) {
    const { box, isMoving, place } = this.drag;
    this.drag = null;
    this.unmark();
    delete box.dataset.dragged;
    if (!isMoving) {
      return;
    }
    // The click that follows the drag must not open the form
    const stopClick = (event) => event.stopPropagation();
    document.addEventListener('click', stopClick, { capture: true, once: true });
    setTimeout(() => document.removeEventListener('click', stopClick, { capture: true }));
    if (isDropped && place) {
      this.move(box, place);
    }
  }

  // Asks the server to move the box to the position of the term, unless it is there
  async move(box, { term, position }) {
    const isThere = box.closest('.plan_term') === term
      && [...box.parentElement.children].indexOf(box) === position;
    if (this.isSaving || isThere) {
      return;
    }
    const button = box.querySelector('.box');
    const body = new FormData();
    body.set('term', term.dataset.term);
    body.set('position', position);
    this.isSaving = true;
    this.form.close();
    const { html, errors } = await this.form.request(button.dataset.moveUrl, body);
    this.isSaving = false;
    this.section.querySelector('.move_error').textContent = errors ? Object.values(errors)[0] : '';
    if (html) {
      this.replace(html, button);
    }
  }
}
