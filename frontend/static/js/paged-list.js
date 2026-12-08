import _ from './i18n.js';
import { fold } from './filter.js';

// A button with the symbol of an arrow, which shows the previous or the next page
function arrowButton(role, symbol, label) {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = role;
  button.title = label;
  button.ariaLabel = label;
  const icon = document.createElement('span');
  icon.className = 'symbol material-symbols-outlined';
  icon.ariaHidden = 'true';
  icon.textContent = symbol;
  button.append(icon);
  return button;
}

// The items of a list that the page has whole, such as the courses of a list of the home page or
// the sections of a course, which a search filters and splits in pages without asking the server.
// The navigation after the list (an empty nav.list_pages of site.css with the size of the pages in
// its data-size) says which items it shows, and its arrows move between the pages. It hides itself
// while the items fit in one page
export default class PagedList {
  // items: the elements of the list, in their order. nav: the navigation of the pages. text:
  // function that returns the text of an item that the search looks into
  constructor(items, nav, text) {
    // The elements of the list, HTMLElement[]
    this.items = items;
    // The text of each item, folded (filter.js), as Map(HTMLElement, string)
    this.texts = new Map(items.map((item) => [item, fold(text(item))]));
    // The items that contain every word of the search, HTMLElement[]
    this.kept = items;
    // The words of the last search, joined, or null before the first one
    this.query = null;
    // Number of the page shown, from 1
    this.page = 1;
    // Most items in a page, number
    this.size = Math.max(1, Number.parseInt(nav.dataset.size, 10) || 10);
    // The navigation of the pages, HTMLElement, and its parts
    this.nav = nav;
    this.summary = document.createElement('p');
    this.summary.className = 'summary';
    this.previous = arrowButton('previous', 'chevron_left', _('Previous'));
    this.number = document.createElement('p');
    this.number.className = 'page';
    this.next = arrowButton('next', 'chevron_right', _('Next'));
    nav.replaceChildren(this.summary, this.previous, this.number, this.next);
    this.previous.addEventListener('click', () => this.show(this.page - 1));
    this.next.addEventListener('click', () => this.show(this.page + 1));
  }

  // Keeps the items that contain every one of the folded words (searchWords() of filter.js), and
  // shows the first page of them. The same search keeps the page shown. Returns how many items
  // the search kept
  filter(words) {
    const query = words.join(' ');
    if (query !== this.query) {
      this.query = query;
      this.kept = this.items.filter((item) => words.every((word) => this.texts.get(item)
        .includes(word)));
      this.show(1);
    }
    return this.kept.length;
  }

  // Shows the page with the number (bounded to the pages that there are) of the kept items, and
  // hides the other items
  show(page) {
    const pages = Math.max(1, Math.ceil(this.kept.length / this.size));
    this.page = Math.min(Math.max(page, 1), pages);
    const first = (this.page - 1) * this.size;
    const shown = new Set(this.kept.slice(first, first + this.size));
    this.items.forEach((item) => { item.hidden = !shown.has(item); });
    this.nav.hidden = pages === 1;
    this.summary.textContent = _('Showing %(first)s to %(last)s of %(total)s', {
      first: first + 1,
      last: first + shown.size,
      total: this.kept.length,
    });
    this.number.textContent = _('Page %(page)s of %(pages)s', { page: this.page, pages });
    this.previous.disabled = this.page === 1;
    this.next.disabled = this.page === pages;
  }
}
