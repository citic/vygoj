import '../components/tab-control.js';
import './admin.js';
import Degrees from './degrees.js';

// The page of an academic unit (academic_unit.html): its form, set up by unit-form.js, and its
// degrees, in tabs, the one of the fragment of the URL (#degrees). Who heads the unit has
// only the degrees, without tabs
document.querySelector('.academic_unit .unit_tabs')?.followFragment();
new Degrees(document.querySelector('.academic_unit .degrees')).start();
