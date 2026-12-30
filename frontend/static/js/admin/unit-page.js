import '../components/tab-control.js';
import './admin.js';
import Curriculum from './curriculum.js';
import Degrees from './degrees.js';
import OfferedSections from './offered-sections.js';
import Offers from './offers.js';
import PlanStudents from './plan-students.js';
import Professors from './professors.js';

// The public page of an academic unit (academic_unit.html): its degrees, its offers of courses, its
// professors, and, only for who manages the unit, the students of its degrees and its form, set up
// by unit-form.js, in tabs, the one of the fragment of the URL (#degrees, #offer, #professors,
// #students, #settings). Below the degrees is
// the curriculum of the study plan of the URL (?plan=<id>), and below the offers the sections of
// the one of the URL (?offer=<id>). Who does not manage the unit gets no buttons that change them
// (.open_form)
document.querySelector('.academic_unit .unit_tabs').followFragment();
new Degrees(document.querySelector('.academic_unit .degrees')).start();
const offers = document.querySelector('.academic_unit .offers');
new Offers(offers).start();
if (offers.querySelector('.section_list')) {
  new OfferedSections(offers).start();
}
new Professors(document.querySelector('.academic_unit .professors')).start();
const students = document.querySelector('.academic_unit .students');
if (students) {
  new PlanStudents(students).start();
}
const curriculum = document.getElementById('curriculum');
if (curriculum) {
  new Curriculum(curriculum).start();
}
