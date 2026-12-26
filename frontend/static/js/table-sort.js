import _ from './i18n.js';

// Sorts the rows of a table that has them all in the page, without asking the server, e.g. the
// students of a section. The tables split in pages are sorted in the server instead
// (data_table.py), with the same headers

const OPPOSITE = { ascending: 'descending', descending: 'ascending' };

// Compares two numbers of a column in the direction. The cells without a number, NaN, go at the
// end in both directions
function compare(first, second, direction) {
  if (Number.isNaN(first) || Number.isNaN(second)) {
    return Number.isNaN(first) - Number.isNaN(second);
  }
  return direction === 'ascending' ? first - second : second - first;
}

// Makes the headers with data-sortable buttons that sort the rows by the number in data-value of
// the cells of their column, or reverse them if they are sorted by it. The rows with the same
// number keep the order of the server, whose column has data-sort
export default function setupTableSort(table) {
  const [body] = table.tBodies;
  const rows = [...body.rows];
  const headers = [...table.tHead.rows[0].cells];

  function sort(header) {
    const direction = OPPOSITE[header.dataset.sort] ?? 'ascending';
    headers.forEach((other) => {
      delete other.dataset.sort;
      other.removeAttribute('aria-sort');
    });
    header.dataset.sort = direction;
    header.setAttribute('aria-sort', direction);
    const { cellIndex } = header;
    const values = new Map(rows.map((row) => [row,
      Number.parseFloat(row.cells[cellIndex].dataset.value)]));
    const sorted = [...rows];
    sorted.sort((first, second) => compare(values.get(first), values.get(second), direction));
    // The rows are in the page already, so this moves them
    body.append(...sorted);
  }

  headers.filter((header) => 'sortable' in header.dataset).forEach((header) => {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'sort';
    // The explanation of the header, if it has one, tells more than how it sorts
    button.title = header.title || _('Sort by %(column)s', { column: header.textContent });
    button.append(...header.childNodes);
    header.append(button);
    button.addEventListener('click', () => sort(header));
  });
}
