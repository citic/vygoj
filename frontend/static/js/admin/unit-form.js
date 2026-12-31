import HeadSearch from './head-search.js';
import LogoField from './logo-field.js';

// The form of an academic unit (academic_unit.html)
const headSearch = document.querySelector('.academic_unit .head_search');
// Who heads an institution does not change its head
if (headSearch) {
  new HeadSearch(headSearch).start();
}
new LogoField(document.querySelector('.academic_unit .logo')).start();
