// The tabs of the page of a student for the professor of their section (section_student.html):
// Exercises, Concepts, and Others, only when the assessment scheme of the section has components of
// tasks. The fragment of the URL selects one (#exercises, #concepts, #others), also the one of the
// concept or task that it names (#concept=<code>, #task=<component id>.<number>), and keeps the one
// that the professor chooses, so a reload shows it. The link back to the page of the section opens
// the same tab there. The scripts of the tabs import this module, so the tab of the URL already
// shows when they look for its concept or its task
import '../components/tab-control.js';

// The tabs of the fragments that name something inside them, by what precedes the =
const TARGET_TABS = { concept: 'concepts', task: 'others' };

const tabs = document.querySelector('.student_page .student_tabs');

// Selects the tab of the fragment of the URL, or else the first one stays
function showTab() {
  const hash = window.location.hash.slice(1);
  const [kind] = hash.split('=');
  tabs.selectPanel(Object.hasOwn(TARGET_TABS, kind) ? TARGET_TABS[kind] : hash);
}

// The id of the panel of the selected tab, which the page of the section has too
function selectedTab() {
  return tabs.panelOf(tabs.selectedIndex).id;
}

showTab();
window.addEventListener('hashchange', showTab);
tabs.addEventListener('change', ({ target }) => {
  // The change events of the fields of the panels bubble to the tabs too
  if (target === tabs) {
    window.history.replaceState(null, '', `#${selectedTab()}`);
  }
});
// The handler only completes the link, so the browser also opens it in another tab or window
const sectionLink = document.querySelector('.breadcrumbs a[href$="#exercises"]');
sectionLink?.addEventListener('click', () => { sectionLink.hash = selectedTab(); });
