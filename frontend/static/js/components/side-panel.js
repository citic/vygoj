// Side panel of every page (the aside #side_panel of base.html), as the dock windows of desktop
// applications: it sits on a side of the page, between the header and the footer of the site
// (site.css), and its separator changes its size. Buttons with data-panel-url show in it the HTML
// fragment of that URL (e.g. the information of a problem, templates/problem_info.html), and hide
// it when they are pressed again. It is hidden when a page loads; its edge and its size are kept
// in localStorage

import _ from '../i18n.js';

// Edges of the window where the panel may be, chosen in its header
const POSITIONS = ['left', 'right', 'top', 'bottom'];
// Keys of localStorage with the edge of the panel, and its width (on the left or right) and its
// height (on the top or bottom) in pixels
const POSITION_KEY = 'side_panel:position';
const WIDTH_KEY = 'side_panel:width';
const HEIGHT_KEY = 'side_panel:height';
// Smallest size of the panel in pixels, and largest share of the window, as site.css clamps it
const MIN_SIZE = 160;
const MAX_SHARE = 0.7;
// Pixels that each arrow key changes the size of the panel, and with Shift
const KEY_STEP = 16;
const BIG_KEY_STEP = 64;
// Milliseconds to wait for the content of the panel
const FETCH_TIMEOUT = 10000;

// Return a paragraph with the given text, for the messages of the panel
function message(text) {
  const paragraph = document.createElement('p');
  paragraph.className = 'status';
  paragraph.textContent = text;
  return paragraph;
}

// Return the size in pixels kept in localStorage under the key, or null if it has none or it is
// not a number
function storedSize(key) {
  const size = Number.parseFloat(window.localStorage.getItem(key));
  return Number.isFinite(size) && size > 0 ? size : null;
}

export default class SidePanel {
  constructor(panel) {
    // The panel, an aside of base.html
    this.panel = panel; // HTMLElement
    // The title of what the panel shows
    this.title = panel.querySelector('header h2'); // HTMLHeadingElement
    // The content of the panel
    this.view = panel.querySelector('.view'); // HTMLElement
    // The handle that changes the size of the panel
    this.splitter = panel.querySelector('.splitter'); // HTMLElement
    // The radio buttons of the edges of the window
    this.positions = panel.querySelector('.dock_position'); // HTMLFormElement
    // The button that opened the panel, which closes it again, or null while it is hidden
    this.owner = null; // HTMLButtonElement
    // An object for each request of content, so an answer that arrives after another request,
    // or after the panel closed, is dropped
    this.request = null; // Object
    // Whether the next frame fits the height of the panel to the window
    this.fitting = false; // Boolean
  }

  // Find the panel of the page, if any, and set it up
  static main() {
    const panel = document.getElementById('side_panel');
    if (panel) {
      new SidePanel(panel).setup();
    }
  }

  setup() {
    this.restore();
    // Buttons that open the panel do nothing without this script, so they show only with it
    document.querySelectorAll('button[data-panel-url]').forEach((button) => {
      button.hidden = false;
    });
    document.addEventListener('click', (event) => {
      const button = event.target.closest('button[data-panel-url]');
      if (button) {
        this.toggle(button);
      }
    });
    this.panel.querySelector('header .close').addEventListener('click', () => this.close());
    this.panel.addEventListener('keydown', (event) => {
      if (event.key === 'Escape' && !event.defaultPrevented) {
        this.close();
      }
    });
    this.positions.addEventListener('change', () => this.place(this.positions.elements.side_panel_position.value));
    this.setupSplitter();
    // The part of the window that shows the page changes when the page scrolls, and when the
    // window or the page changes its size. A narrow window moves the panel on the left or right to
    // the bottom (side-panel.css)
    window.addEventListener('scroll', () => this.requestFit(), { passive: true });
    window.addEventListener('resize', () => {
      this.updateSplitter();
      this.requestFit();
    });
    new ResizeObserver(() => this.requestFit()).observe(this.panel.parentElement);
  }

  // Put the panel on the edge and with the sizes that localStorage kept
  restore() {
    const position = window.localStorage.getItem(POSITION_KEY);
    this.place(POSITIONS.includes(position) ? position : 'right', false);
    const width = storedSize(WIDTH_KEY);
    const height = storedSize(HEIGHT_KEY);
    if (width) {
      document.documentElement.style.setProperty('--side-panel-width', `${width}px`);
    }
    if (height) {
      document.documentElement.style.setProperty('--side-panel-height', `${height}px`);
    }
  }

  // Put the panel on the given edge of the window, and keep it unless save is false
  place(position, save = true) {
    if (!POSITIONS.includes(position)) {
      return;
    }
    this.panel.dataset.position = position;
    this.positions.elements.side_panel_position.value = position;
    if (save) {
      window.localStorage.setItem(POSITION_KEY, position);
    }
    this.fit();
    this.updateSplitter();
  }

  // Show the content of the button in the panel, or hide the panel if the button opened it
  toggle(button) {
    if (!this.panel.hidden && this.owner === button) {
      this.close();
    } else {
      this.open(button);
    }
  }

  // Show the panel with the HTML fragment of the URL of the button: only fragments of this site,
  // which the server renders from templates that escape the data of users and course repos
  async open(button) {
    const url = new URL(button.dataset.panelUrl, window.location.href);
    if (url.origin !== window.location.origin) {
      return;
    }
    this.setOwner(button);
    this.panel.hidden = false;
    this.fit();
    this.updateSplitter();
    this.title.textContent = '';
    this.view.replaceChildren(message(_('Loading…')));
    const request = {};
    this.request = request;
    try {
      const response = await fetch(url, { signal: AbortSignal.timeout(FETCH_TIMEOUT) });
      if (!response.ok || !response.headers.get('Content-Type')?.startsWith('text/html')) {
        throw new Error(`HTTP ${response.status}`);
      }
      const html = await response.text();
      if (this.request === request) {
        this.show(new DOMParser().parseFromString(html, 'text/html'));
      }
    } catch (error) {
      if (this.request === request) {
        console.error(`could not load ${url.pathname}: ${error}`);
        this.view.replaceChildren(message(_('The panel could not be loaded. Try again later.')));
      }
    }
  }

  // Move the content of the parsed fragment into the panel: its first element tells the title of
  // the panel (data-panel-title), and its bars take their length from their data-share, a
  // percentage, which CSS cannot read from an attribute yet
  show(fragment) {
    const content = fragment.body.firstElementChild;
    this.title.textContent = content?.dataset.panelTitle ?? '';
    this.view.replaceChildren(...fragment.body.children);
    this.view.querySelectorAll('[data-share]').forEach((bar) => {
      const share = Number(bar.dataset.share);
      bar.style.setProperty('--share', Number.isFinite(share) ? Math.min(Math.max(share, 0), 100) : 0);
    });
    this.view.scrollTop = 0;
  }

  // Hide the panel and drop its content. The focus inside it goes back to the button that opened
  // it, so keyboard users do not lose their place
  close() {
    const { owner } = this;
    const focused = this.panel.contains(document.activeElement);
    this.request = null;
    this.panel.hidden = true;
    this.setOwner(null);
    this.view.replaceChildren();
    if (focused && owner?.isConnected) {
      owner.focus();
    }
  }

  // Mark the button that opened the panel as expanded, and the one before it as not
  setOwner(button) {
    this.owner?.setAttribute('aria-expanded', 'false');
    this.owner = button;
    button?.setAttribute('aria-expanded', 'true');
  }

  // Make the panel on the left or right as high as the part of the window that shows the page
  // beside it, between the header and the footer of the site, which scroll with the page, so its
  // end is always in the window (--visible-height of side-panel.css). The page never gets higher
  // for the panel, so the height does not change the part of the window that it measures
  fit() {
    this.fitting = false;
    if (this.panel.hidden || !this.sideways()) {
      return;
    }
    const box = this.panel.parentElement.getBoundingClientRect();
    const bottom = Math.min(box.bottom, document.documentElement.clientHeight);
    // Where it sticks: the top of the window, or the header of the site that stays there
    const top = Number.parseFloat(window.getComputedStyle(this.panel).top) || 0;
    const visible = bottom - Math.max(box.top, top);
    this.panel.style.setProperty('--visible-height', `${Math.max(visible, 0)}px`);
  }

  // Fit the panel in the next frame, once for all the events of a frame
  requestFit() {
    if (!this.fitting) {
      this.fitting = true;
      window.requestAnimationFrame(() => this.fit());
    }
  }

  // The side of the page where the panel is now: its data-position, or the bottom for the left
  // and right on narrow windows, as side-panel.css tells in --edge
  edge() {
    const edge = getComputedStyle(this.panel).getPropertyValue('--edge').trim();
    return POSITIONS.includes(edge) ? edge : this.panel.dataset.position;
  }

  // Whether the panel is on the left or right edge, where its size is its width
  sideways() {
    return ['left', 'right'].includes(this.edge());
  }

  // The current size of the panel in pixels, and the largest one for the window
  size() {
    const box = this.panel.getBoundingClientRect();
    return this.sideways() ? box.width : box.height;
  }

  maxSize() {
    const { clientWidth, clientHeight } = document.documentElement;
    return Math.max(MIN_SIZE, (this.sideways() ? clientWidth : clientHeight) * MAX_SHARE);
  }

  // Set the size of the panel in pixels, within its limits, and keep it unless save is false
  resize(size, save = true) {
    const bounded = Math.round(Math.min(Math.max(size, MIN_SIZE), this.maxSize()));
    const [property, key] = this.sideways()
      ? ['--side-panel-width', WIDTH_KEY] : ['--side-panel-height', HEIGHT_KEY];
    document.documentElement.style.setProperty(property, `${bounded}px`);
    if (save) {
      window.localStorage.setItem(key, String(bounded));
    }
    this.updateSplitter();
  }

  // The separator follows the pointer while it is dragged, and the arrow keys toward the page make
  // the panel bigger (Shift for bigger steps), and Home and End make it the smallest and largest
  setupSplitter() {
    this.splitter.addEventListener('pointerdown', (event) => {
      if (event.button !== 0) {
        return;
      }
      event.preventDefault();
      this.splitter.setPointerCapture(event.pointerId);
      this.splitter.dataset.dragging = 'true';
      const start = { x: event.clientX, y: event.clientY, size: this.size() };
      const move = (moved) => this.resize(this.sizeAt(start, moved), false);
      const end = () => {
        this.splitter.removeEventListener('pointermove', move);
        delete this.splitter.dataset.dragging;
        this.resize(this.size());
      };
      this.splitter.addEventListener('pointermove', move);
      this.splitter.addEventListener('lostpointercapture', end, { once: true });
    });
    this.splitter.addEventListener('keydown', (event) => {
      const step = event.shiftKey ? BIG_KEY_STEP : KEY_STEP;
      const growing = {
        left: 'ArrowRight', right: 'ArrowLeft', top: 'ArrowDown', bottom: 'ArrowUp',
      }[this.edge()];
      const shrinking = {
        left: 'ArrowLeft', right: 'ArrowRight', top: 'ArrowUp', bottom: 'ArrowDown',
      }[this.edge()];
      const sizes = {
        [growing]: this.size() + step,
        [shrinking]: this.size() - step,
        Home: MIN_SIZE,
        End: this.maxSize(),
      };
      if (Object.hasOwn(sizes, event.key)) {
        event.preventDefault();
        this.resize(sizes[event.key]);
      }
    });
  }

  // The size of the panel after its separator moved from the start of a drag ({x, y, size}) to the
  // pointer of the event: the panel grows toward the page. It counts the move, not the distance to
  // the edge of the window, where the panel is not always (e.g. the one on the top is below the
  // header of the site until the page scrolls)
  sizeAt(start, moved) {
    const dx = moved.clientX - start.x;
    const dy = moved.clientY - start.y;
    return start.size + {
      left: dx, right: -dx, top: dy, bottom: -dy,
    }[this.edge()];
  }

  // Tell assistive technologies the orientation of the separator and the size of the panel
  updateSplitter() {
    if (this.panel.hidden) {
      return;
    }
    this.splitter.setAttribute('aria-orientation', this.sideways() ? 'vertical' : 'horizontal');
    this.splitter.setAttribute('aria-valuemin', String(MIN_SIZE));
    this.splitter.setAttribute('aria-valuemax', String(Math.round(this.maxSize())));
    this.splitter.setAttribute('aria-valuenow', String(Math.round(this.size())));
  }
}
