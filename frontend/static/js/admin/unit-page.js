import '../components/tab-control.js';
import './admin.js';
import Curriculum from './curriculum.js';
import Degrees from './degrees.js';

// The page of an academic unit (academic_unit.html): its form, set up by unit-form.js, and its
// degrees, in tabs, the one of the fragment of the URL (#degrees). Who heads the unit has only the
// degrees, without tabs. Below them is the curriculum of the study plan of the URL (?plan=<id>)
document.querySelector('.academic_unit .unit_tabs')?.followFragment();
new Degrees(document.querySelector('.academic_unit .degrees')).start();
const curriculum = document.getElementById('curriculum');
if (curriculum) {
  new Curriculum(curriculum).start();
}
