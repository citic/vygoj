import '../components/tab-control.js';
import './admin.js';
import Curriculum from './curriculum.js';
import Degrees from './degrees.js';
import Professors from './professors.js';

// The public page of an academic unit (academic_unit.html): its degrees, its professors, and, only
// for who changes the unit, its form, set up by unit-form.js, in tabs, the one of the fragment of
// the URL (#degrees, #professors, #settings). Below the degrees is the curriculum of the study plan
// of the URL (?plan=<id>). Who does not manage the unit gets no buttons that change them
// (.open_form)
document.querySelector('.academic_unit .unit_tabs').followFragment();
new Degrees(document.querySelector('.academic_unit .degrees')).start();
new Professors(document.querySelector('.academic_unit .professors')).start();
const curriculum = document.getElementById('curriculum');
if (curriculum) {
  new Curriculum(curriculum).start();
}
