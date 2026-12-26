// Searches that filter the rows of a list in the page while the user types, without asking the
// server: a list_search form without action (macros.html), such as the contents of a course and the
// lists of courses of the home page, whose pages have every row. Searches of tables of data split
// in pages are made in the server instead (ListSearch of site.js)

// The text in lowercase and without accents, e.g. 'Introducción' is 'introduccion'
export function fold(text) {
  return text.normalize('NFD').replace(/\p{Diacritic}/gu, '').toLowerCase();
}

// The folded words of the search field of the form, none if there is no search
export function searchWords(form) {
  const { value } = form.querySelector('input[type="search"]');
  return fold(value).split(/\s+/).filter(Boolean);
}

// The folded terms of the search field of the form, none if there is no search, as { field, text }:
// a word that names one of the given fields before a colon, e.g. concept:loop is the text loop in
// the field concept, whose text may have spaces between quotes, e.g. concept:"nested loops", also
// before the user types the last quote, or any other word, without a field (null). The text of a
// field that the user has not typed yet is empty
export function searchTerms(form, fields) {
  const { value } = form.querySelector('input[type="search"]');
  const terms = fold(value).match(/[^\s":]+:"[^"]*"?|\S+/g) ?? [];
  return terms.map((term) => {
    const colon = term.indexOf(':');
    const field = term.slice(0, Math.max(colon, 0));
    return fields.includes(field)
      ? { field, text: term.slice(colon + 1).replaceAll('"', '').trim() }
      : { field: null, text: term };
  });
}

// Applies the search of the form with filter() while the user types, which also shows or hides the
// X that clears it. Enter sends nothing, and the X clears the search. The form is hidden until this
// script works, since the server does not filter these rows
export function setupPageFilter(form, filter) {
  const input = form.querySelector('input[type="search"]');
  form.addEventListener('input', () => filter());
  form.addEventListener('submit', (event) => event.preventDefault());
  form.querySelector('.clear').addEventListener('click', (event) => {
    event.preventDefault();
    input.value = '';
    input.focus();
    filter();
  });
  form.hidden = false;
}

// Keeps the container of a search and its table (.filtered_table of site.css), which is as wide as
// the table, with the width of the whole table while the search hides rows or columns of it, so the
// search does not move while the user types. showAll() shows them again to measure that width, at
// the start of a search. The width is not rounded, which would move the search a pixel, and a
// container in a hidden tab has none
export function keepWidth(container, searching, showAll) {
  if (!searching) {
    container.style.removeProperty('--full-width');
  } else if (!container.style.getPropertyValue('--full-width')) {
    showAll();
    const { width } = container.getBoundingClientRect();
    if (width > 0) {
      container.style.setProperty('--full-width', `${width}px`);
    }
  }
}
