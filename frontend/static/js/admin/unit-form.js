import HeadSearch from './head-search.js';
import LogoField from './logo-field.js';

// The form of an academic unit (academic_unit.html)
new HeadSearch(document.querySelector('.academic_unit .head_search')).start();
new LogoField(document.querySelector('.academic_unit .logo')).start();
