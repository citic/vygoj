# VygOJ frontend client (vanilla HTML/CSS/JavaScript)

Static files served by the Flask frontend at the site root (`static_url_path=''`), so
`static/js/site.js` is requested as `/js/site.js`. There is no bundler, transpiler, or framework:
browsers load these files as they are. The parent `frontend/CLAUDE.md` also applies here.

## Layout

- `js/vyg.js`: client copy of the shared model (see "Shared model" in the root `CLAUDE.md`).
- `js/site.js`: behavior common to all pages (loaded from `base.html`).
- `js/load-chart.js` (`LoadChart`): imported by `site.js`, it draws the load of the judge in the
  last hour in the footer of the pages of logged users, a column of pixels per minute, from the
  `load` of `/status` (see "Chart of the load" in `design/readme.adoc`). Its `columnsPath()` draws
  the charts of the monitor of the backends too.
- `js/storage-owner.js`: deletes the `localStorage` of another user (its `owner` key is not the
  `data-storage-owner` of `<html>`), before any other script reads it: a classic script in the
  head of the pages of logged users, so it runs before their modules (see "Data in the browser"
  in `design/readme.adoc`).
- `js/confirm.js`: asks before a form is sent, with the text of the `data-confirm` attribute of its
  pressed button, of the form, or of its chosen option. It is the other classic script in the head
  of those pages, so a button pressed while the modules load asks too: write `data-confirm` in the
  template, and never ask with a listener of a module (see "Confirmations" in
  `design/readme.adoc`).
- `js/session-activity.js`: imported by `site.js`, it tells the server that the user is active in
  a page of a logged user (keys, clicks, the wheel, touches), at most every
  `data-activity-interval` seconds of the `#session_ended` notice of `base.html`, so a session
  that is not trusted does not end while the user types without requests, and shows the notice
  with a link to log in again when the session ended (see "Sessions" in `design/readme.adoc`).
- `js/header.js`: imported by `site.js`, it applies and saves the color scheme chosen in the menu
  of the user of the header. The menus are popovers of the browser, without scripts. Its styles are
  in `css/header.css`, which `site.css` imports.
- `js/header-menus.js`: imported by `site.js`, it asks for the lists of the menus of courses,
  units, and deadlines of the header when they open (`data-url` of `.list`), and saves their stars
  (`aria-pressed`). The other menus of a narrow window are in `.site_menus`, a popover there and a
  part of the bar in a wide one: the 641 pixels of the script and of `css/header.css` are the same
  (see "Header of the site" in `design/readme.adoc`).
- `js/deadline-count.js`: `DeadlineCount`, the badge of the menu of deadlines, whose count the tab
  keeps some minutes (`sessionStorage`). A page whose exercise gets another grade sends
  `GRADED_EVENT` to the window (see "Menu of deadlines" in `design/readme.adoc`).
- `js/site-search.js`: imported by `site.js`, the search of the header, which its button, Ctrl+K, or
  ⌘K opens, but not inside the code editors, whose commands start with those keys, nor under a
  modal dialog. A new shortcut of the site follows the same rules (see "Search of the site" in
  `design/readme.adoc`).
- `js/color-scheme.js`: whether the page is dark (`isDark()`) and when that changes
  (`onSchemeChange()`), by the user or by the system. Scripts that color something that CSS cannot,
  as the code editors and the diagrams, use it: never `matchMedia('(prefers-color-scheme: dark)')`,
  which ignores the scheme that the user chose.
- `js/filter.js`: searches that filter the rows of a list in the page, without asking the server,
  by their words, or by terms that name a field (`searchTerms()`, e.g. `concept:loop` or
  `concept:"nested loops"`). A search ends where its table does, not at the edge of the page: put
  both in a `filtered_table` (`site.css`) when the table is narrower than the page, and call
  `keepWidth()` in the filter, so the search does not move while it hides rows or columns.
- `js/table-columns.js`: `TableColumns`, the columns of a table that the user hides with the menu
  above it (`column_menu` of `macros.html`; `data-hidden-columns` and `data-shown-columns` of the
  table, for the rules of `courses.css`) and resizes, kept in `localStorage`, for the contents of a
  course, and only hides, for the concepts of a section. `js/column-resizer.js` has the separators
  of the headers that set the widths of the columns, dragged or moved with the arrow keys, shared
  with `js/section/progress-table.js` (`css/column-resizer.css`).
- `js/form-rows.js`: `FormRows`, the rows of a list of a form (a `FieldList` of WTForms) that the
  user adds and removes, numbered as the server names their fields: the breaks of the calendar of
  an institution, and the lists of a résumé.
- `js/fieldset-toggles.js`: imported by `site.js`, the titles of the fieldsets of every page, which
  collapse them (`data-collapsed`, `form.css`), with their states in `localStorage`, by the classes
  of the page and of the fieldset, or by section and ref in the assessment schemes, but the ones
  with `data-unkept`; it expands the ones with errors of the server, a field that is not valid when
  the form is sent, or the target of the fragment of the URL. Scripts expand one with
  `setExpanded()`, and ask whether a form is valid with `form.matches(':invalid')`, not with
  `checkValidity()`, whose `invalid` events would expand its fieldsets while the user types (see
  "Fieldsets" in `design/readme.adoc`).
- `js/copy-field.js`: `copyField()`, the button that copies the text of a field (the password of a
  section, the public link of a résumé).
- `js/material-dates.js`: the dates when the materials of a course open and close
  (`shown_time` of `macros.html`), in the time zone of the browser, in parts in the contents of
  a course (`data-compact`, the same ones as `compact_time()` of the server), with the time left
  in the problems and pages, in the titles of the others, and in parts beside the dates of the
  contents of a course (`showCompactLeft()`, e.g. `17h 33min left`), counted from the seconds that
  the server sends (`data-seconds`), not from the clock of the computer. While the page is open, it
  updates the state and the urgency of the deadlines (`data-state`, `data-urgency`, whose
  `--urgency-color` of `site.css` goes from green to orange, and red in the last two days) and the
  hours left of the ones of the last day (`--hours-left`), which blink in the contents of a course
  while the user has not passed their material (`courses.css`), and `whenClosed()` calls the
  function of a problem or page that leaves it read only when its deadline passes
  (`showReadOnly()` of `problem.js`, `close()` of `page.js`), with its `#closed_notice`. `site.js`
  sets them up in every page, and `course/deadline-editor.js` the ones that the server answers.
- `js/paged-list.js`: `PagedList`, the items of a list in the page that a search filters and splits
  in pages, without asking the server (the lists of courses of the home page and their sections).
- `js/progress.js`: grades and progress of students: their levels (`GRADE_LEVELS`, the same as
  `src/courses/material_points.py`), shown in their colors with `data-grade-level` (rules of
  `site.css`), or `UNATTEMPTED`, the gray 0 of a progress where nothing was attempted
  (`someAttempted()`), their text rounded half up (to two decimals for the totals and averages
  of the page of a section), and `weightedProgress()`, the progress weighed by the weights of the
  materials, for the course page, the problem page, and the page of a section.
- `js/section/`: the page of a section (`section.html`): `section.js`, the form of its settings (also
  of a section that no professor saved yet, `data-unconfigured`, whose end and archive dates it
  estimates at once; the professors of a coordinated course only write its password, and who
  coordinates it does not have that field), with `lesson-calendar.js` (`LessonCalendar`), the weeks
  that the estimate of its end date skips and the holidays of its institution,
  `assessment.js`, the form of its assessment schemes (`section_assessment.html`), a
  fieldset for the scheme of the section and one for each nested scheme of its tree: the (+) and (−)
  buttons of the rows of their components, and the one that duplicates a row, which it numbers and
  whose fields it names by the positions of their schemes and rows, the breakdown of each component,
  whose _Create a scheme_ adds a new nested scheme at the end (_Remove_ removes it), and whose
  scheme gives the component the tasks of its tree, read only, the names of the schemes, checked
  while the professor types them (`data-name-url`), the schemes that the professor may not change,
  read only, with _Copy_, which makes them schemes of the section, and the list of the schemes with a name, which
  shows the chosen one, and whose _Apply_ asks first, the sums of the tasks and of the weights of
  each scheme, invalid while the weights are not 100 (`setCustomValidity()`), the rubric of the
  concepts, the one of VygOJ again when theirs is removed (`data-default`), the (−) and the
  breakdowns of the components with grades disabled, with a title that tells why in their span or
  cell (`data-locked`), and the least numbers of tasks and of the ones that count that keep their
  grades (`min`), and _Apply_ enabled while the form is valid and changed, or not applied yet to
  all the sections of a coordinated course (`data-unapplied`), whose professors get the form
  disabled and without buttons; `rubric-fieldsets.js`
  (`RubricFieldsets`), the fieldsets of the rubrics and of the scales of levels of that form, after
  the schemes: the (+) and (−) of the rows of their criteria and levels, which it numbers and names
  by the positions of their fieldsets and rows, _Create a rubric_ of a breakdown and _Create a
  scale_ of a breakdown or of a criterion, which add a new one (_Remove_ removes it), titled by its
  type and name, or by the first row that chooses it (`titleName()`), the kind of each scale
  (`data-kind`, continuous while its _Continuous scale_ box is checked), the sums of the weights of
  the criteria, the least value of each level (`min`), and _Copy_ of the read only ones and
  of the ones that graded tasks or concepts (`data-locked`), and of the ones of VygOJ, which adds an
  editable copy after them;
  `form-tables.js`, the helpers of the tables of both (renaming the fields, the options of the
  selects, and the sums of the weights, `showSum()`, whose last field is invalid while they are not
  100, after the own error of each field); `student-list.js`, the Students tab
  (`section_students.html`), its form that adds students, and the filter, the button that hides and
  shows the ones who withdrew (`#show_withdrawn`, kept in `localStorage`), and the sorting of their
  table (`js/table-sort.js`, for the tables that have all their rows in the page:
  the headers with `data-sortable` sort by the number in `data-value` of their cells);
  `signature-form.js`, the form of that tab that opens the signature sheets, whose fields it checks
  and keeps in `localStorage`, by section (see "Signature sheets" in `design/readme.adoc`);
  `section-page.js`, its tabs (Exercises, Concepts, Others, Students, Settings, Assessment, and
  Letter, chosen by the fragment of the URL, which the links to the other sections keep), and
  `progress-table.js` (`ProgressTable`), the table of the progress of its students in the exercises, in the concepts, or in the tasks of the components of
  tasks of its scheme (`KINDS`, by the `data-kind` of the
  table), which the professor transposes, resizes, and filters, and which scrolls sideways in its
  frame while it is wider than the page; the grades of problems and pages are links to the review of
  their student, the achievements of the concepts to their rows in the pages of the students
  (`#concept=<code>`), whose empty cells draw (+) under the pointer, which opens a new assessment
  and goes there, with a column of links to the problems and pages that cover each concept, which
  `TableColumns` hides, and the concepts without any in red after a warning, the scores of the
  tasks to their rows there (`#task=<component id>.<number>`), the grade of a component averages
  the best tasks that count of each student, with the others crossed out (`data-dropped`), or
  weighs the grades of the components of the scheme that breaks it down (`gradeOf()`), and the
  names of the students are links to the same tab of their pages, after their avatars, if some
  student has one (`avatarOf()`, an icon for the others), and the exercises whose deadline was
  extended for a student have an icon before their grade (`markExtension()`, colored by its
  `data-state`) (see "Page of a section" and "Review of a student" in `design/readme.adoc`).
  `student-tabs.js` has the tabs of the page of a student (`section_student.html`): it selects the
  one of the fragment of the URL (`#exercises`, `#concepts`, `#others`, `#profile`, a concept, or a
  task) and keeps the one that the professor chooses there. The link to the section opens the same
  tab, or its students from Profile (`SECTION_TABS`). The scripts of the tabs import it, so their tab
  already shows when they look for the concept or task of the fragment. `student-exercises.js` is
  the Exercises tab, the contents of the course as the student sees them (`ContentsTable`).
  `student-concepts.js` (`EditableConceptTable`, which extends `ConceptTable` of
  `js/concept-table.js`) is the table of the concepts of the page of a student
  (`section_student.html`): its values, checked with the ones of the scale of their criterion
  (`data-values` of the header), move to the next field once they are whole and save themselves
  when their field is left, its notes 5 seconds after the last key, the saves of a row one after
  another (`RowSaves` of `row-saves.js`, shared with `task-grades.js`: the timers of the notes, the
  queue of each row, the timeout of each save, the state of the saves and the messages of the failed
  ones, and the question before leaving while a save waits), with the state of the saves of the
  page in the header of the concepts, the (i) buttons of the
  headers of the criteria show how to assess them in the side panel
  (`templates/assessment_scale.html`), the last assessment of a concept closes when the server
  closes it (the `closes_in` of its state), [+] opens a new assessment, the dates of the history
  show the earlier ones, read only, and the grade of the student in the section below their name
  follows the answers, with its components; its frame scrolls it sideways only while it
  is wider than the page, as the one of `ProgressTable` (`js/wide-frame.js`), so its headers
  stick to the window; the prerequisites to review before the concepts that the student does not achieve
  follow the answers (`showSuggestions()`, from `templates/concept_suggestions.html`), and the
  buttons of the concepts of other courses show in the side panel how the student did there
  (`templates/concept_requisites.html`); and the
  concept of the fragment of the URL (`#concept=<code>`), e.g. of the link of a prerequisite,
  shows in the middle of the window with its first value focused (see "Assessment of concepts" in
  `design/readme.adoc`).
  `task-grades.js` (`TaskGrades`) is the Others tab of that page, when the assessment scheme of
  the section has components of tasks (`templates/task_macros.html`): the scores of the tasks save
  themselves when their field is left, or the levels of the criteria of a component with a
  rubric, which send the values of every criterion of the task (`criteria`), or the level of the
  task in a component with a scale (`scale_value`), chosen from a list of the levels: the value
  of a level of a discrete scale, whose score is read only, or the range of a level of a
  continuous one, whose value the professor types in the field after the list
  (`scale-ranges.js`: enabled while a level is chosen, with the range of the level as its
  placeholder, `[72.5, 82.5[`, and invalid and red while its value is out of it, so it is not
  sent; a criterion sends its saved value meanwhile, the `defaultValue` of its field), and their
  notes for the student and for the professor as the ones of the concepts; the answer updates
  the date of the task, its score, the grade of its component and of the components of the
  schemes above it, and the tasks that do not count, crossed out; it focuses the first field of
  the task of the fragment of the URL (`#task=<component id>.<number>`). `section-grade.js` shows
  the grade of the student in the section below their name, with its components, from the answers
  of both.
- `js/concept-table.js`: `ConceptTable`, the table of the concepts of a student with their
  assessments (`templates/concept_macros.html`), read only: the dates of the history of a concept
  show its earlier assessments and the last one again, the times in the time zone of the browser,
  the values of earlier assessments that count in gray, the notes for the student a paragraph per
  line, its search, its frame, which scrolls it sideways only while it is wider than the page, and
  the concept of the fragment of the URL (`#concept=<code>`), marked and shown in the middle of the
  window, also when the search hid it, which the links of the prerequisites to review change
  (`showTarget()`).
  It is the Concepts tab of the course page, and the base of the table of the professor
  (`section/student-concepts.js`) (see "Assessment of concepts" in `design/readme.adoc`).
- `js/table-file.js`: `setupTableFile()`, the field of a CSV, TSV, or text file (`table_file` of
  `macros.html`): its fieldset takes a dropped file, and its button is enabled when there is one.
- `js/admin/`: `admin.js`, the files that the pages of administrators import,
  `institution-calendar.js`, the rows of the breaks of the calendar of an institution, and
  `unit-filter.js` (`UnitFilter`), the search that filters the tree of its units, with the ones that
  contain the units found in gray (`data-context`) (see "Filter of the units" in
  `design/readme.adoc`).
- `js/<page>/<page>.js`: one module per page (`problem/`, `course/`, `courses/` for the home page,
  `page/` for the pages of courses, `user/`). The home page of a student also has the grids of their
  study plans (`CurriculumGrid` below, `templates/student_plan_macros.html`), whose colors tell the
  state of each course (`data-state`, `css/student-plan.css`), not its unit, and below each plan
  `StudentSchedule` (`courses/student-schedule.js`), the `WeekGrid` with the lessons of the student in
  a term, the one of the attempt (`data-attempt`) that they press in the plan. `course/course.js` opens the version of the course
  that the professor chooses below its header, the last one or the one of a section
  (`section_choice`), at the same position of the page, and selects the tab of the course page,
  Exercises, Concepts, or Others, by the fragment of the URL (`#concepts`, `#concept=<code>`,
  `#others`; the fragments
  of Exercises are the materials that Return to the course scrolls to), with `selectPanel()` of
  `<tab-control>`, as `section-page.js` does, and shows the dates of the tasks of Others in the time
  zone of the browser.
- `js/picture-file.js`: `PictureFile`, the picture that the user chooses in a file field, read and
  checked, and `canvasFile()`, the one that a canvas shows as a file, for the photo of an avatar and
  the logo of a unit.
- `js/server-search.js`: `ServerSearch`, the requests of a text field that asks the server for what
  the user writes, and the option that the arrow keys mark. `SearchField` and the search of the
  header extend it.
- `js/search-field.js`: `SearchField`, the combobox of a text field that lists what the server finds
  while the user writes, with the `search_field` class of `form.css` in its container. `HeadSearch`,
  `ProfessorSearch`, `CourseSearch`, and `TeachingUnit` (below) extend it: extend it too for another
  field of this kind. `js/chosen-field.js`: `ChosenField`, the one where the user chooses several
  items, shown as a list with buttons that remove them and sent in hidden fields, which
  `SectionProfessors` and `ReservedDegrees` extend.
- `js/admin/monitor.js`: the monitor of the backends (`monitor.html`), which replaces its elements
  that change (the ones with `data-fresh` of `monitor_state.html`) at the rate of its field, and
  `PastDays`, the button that shows the days before today of a backend. `js/admin/day-charts.js`
  draws their charts, one per day with a pixel per minute, in 8 pieces of 3 hours that `admin.css`
  puts in 1, 2, 4, or 8 rows, and the text of the minute under the pointer (see "Monitor of the
  backends" in `design/readme.adoc`).
- `js/admin/unit-form.js`: the form of an academic unit, with `HeadSearch` (`head-search.js`), the
  `SearchField` that finds its head among the registered users, and `LogoField` (`logo-field.js`), its
  logo: the chosen picture, reduced to the pixels that the server keeps, or the image of the address
  that the user writes, shown before the form is sent.
- `js/admin/unit-page.js`: the public page of an academic unit, with its degrees, its offers,
  its professors, the students of its degrees, only for who manages it, and its form in tabs, by the
  fragment of the URL (`#degrees`, `#offer`, `#professors`, `#students`, `#settings`). Its scripts
  also run for visitors and for who changes nothing, whose page has no forms, buttons
  (`.open_form`), CSRF token, nor private cells, so they must work without them. `Degrees`
  (`js/admin/degrees.js`) is the table of the degrees and their study plans
  (`templates/degree_macros.html`), and `Offers` (`js/admin/offers.js`) the one of these plans and
  their offers of courses (`templates/offer_macros.html`), and `OfferedSections`
  (`js/admin/offered-sections.js`) the one of the courses of the chosen offer with their sections
  (`templates/offered_section_macros.html`, `css/offered-courses.css`), and the other view of them,
  the curriculum of the plan, where each course has a tab per section and the button that adds the
  next one, whose form has `SectionProfessors` (`js/admin/section-professors.js`) and
  `ReservedDegrees` (`js/admin/reserved-degrees.js`), the careers that the section is reserved for,
  listed below the text, and the one of
  who coordinates a course `CourseCoordinator` (`js/admin/course-coordinator.js`), also for who
  coordinates an emphasis in the form of `Curriculum`, the three an
  `EditableTree` (`js/admin/editable-tree.js`), and `Professors` (`js/admin/professors.js`) the two
  tables of the professors (`templates/professor_macros.html`), which the server answers again after
  each change. `WeekSchedule` (`js/admin/week-schedule.js`) is the schedule of the week of the
  section or course that the user chooses in `OfferedSections`, with the lessons of its neighbors and
  corequisites and their clashes, from the `data-courses` that the server answers, a `WeekGrid`
  (below). `ProfessorSearch` (`js/admin/professor-search.js`) is the `HeadSearch` of a new professor,
  which also tells their base unit to the form, and `ProfessorFilter` (`js/admin/professor-filter.js`)
  the search that filters both tables, which stays after a change. `PlanStudents`
  (`js/admin/plan-students.js`) is the tab of the students of the study plans
  (`templates/student_macros.html`), whose names open the form that changes them,
  `PlanStudentList` (`js/admin/plan-student-list.js`) its table for who does not head the unit, and
  `PlanProgress` (`js/admin/plan-progress.js`) the one of who does, with their grades in the courses
  of the plan: a `ProgressTable` (`js/section/progress-table.js`) that changes its `storageKey()`,
  `counts()` (the grades that the averages take), `completeCell()`, and `studentLabel()`. The styles
  of both tables are in `css/progress-table.css`, which `courses.css` and `admin.css` import.
- `js/admin/curriculum.js`: `Curriculum`, the curriculum of a study plan in that page
  (`templates/curriculum_macros.html`, `css/curriculum.css`), which the server answers again after
  each change: the boxes of the courses, their forms (`FloatingForm`), and their moves, dragged with
  the events of the pointer or with Shift and the arrow keys, also to the electives, which have no
  places, and the form of the emphases, whose changes update the address of the page
  (`data-page-url`). `CurriculumGrid` (`js/admin/curriculum-grid.js`), which the offers of courses
  and the study plans of the home page share, gives the widths of the boxes to the styles from their credits (`--width`, `--total`), and
  their colors from the units that teach them (`data-color`, the palette of `curriculum.css`).
  The boxes have the same height, and `CourseNames` (`js/admin/course-names.js`) takes words out of the
  middle of the names that do not fit: a new line in a box takes its room from the name.
  `CourseSearch` (`js/admin/course-search.js`) is the `SearchField` of the code, which finds the
  courses of the institution and fills the form, and `TeachingUnit` (`js/admin/teaching-unit.js`)
  the one of the unit, which the first letters of the code choose (see "Curriculum of a study plan"
  in `design/readme.adoc`). `RequisiteArrows` (`js/admin/requisite-arrows.js`) draws the arrows from
  the requisites and corequisites of each course, in an SVG image over the boxes, from the ids that
  they have (`data-requisites`, `data-corequisites`, `data-late`), and highlights the ones of the
  course under the pointer or with the focus (`data-linked`) (see "Requisites" there).
- `js/week-grid.js`: `WeekGrid`, the schedule of a week (`templates/week_schedule_macros.html`,
  `css/week-schedule.css`), which draws the lessons that the classes that extend it choose, folds,
  and has the days in its rows or columns (`data-days`), which `transposeButton()`
  (`js/transpose-button.js`) changes, as in the tables of the progress of a section. Extend it, and
  call its macro, for another schedule (see "Week schedule" in `design/readme.adoc`).
- `js/tree-table.js`: `TreeTable`, a table whose rows are a tree (`data-level`), where the titles
  fold the rows inside them and the header all of them, with the folded ones in `localStorage`, and
  its styles, `css/tree-table.css` (`tree_table` class): the contents of a course and the degrees
  of a unit. Use both for another table of this kind.
- `js/floating-form.js`: `FloatingForm`, a small form that floats beside the button that opens it,
  from a `<template>`, and shows in its fields the errors that the server answers, or asks the
  question that it answers with status 409 before sending the form again. Its `.delete`
  button, if it has one, deletes what the form changes, after asking (`data-delete-url` and
  `data-delete-question` of the button that opened it). Use it, with the `floating_form` class of
  `form.css`, to change a row of a table without another page. The
  `DeadlineEditor` below shares only the class, because it saves itself.
- `js/user/avatar-editor.js`: `AvatarEditor`, the photo of the user in their preferences
  (`user.html`): it shows the chosen file in a canvas, where the user drags it, moves it with the
  arrow keys, and zooms it, and puts that square, reduced, in the place of the file when the form
  is sent (`formdata` event), so the original photo never leaves the computer (see "Avatars" in
  `design/readme.adoc`). The avatars are shown with the `avatar` class of `site.css`, whose size
  is the `--avatar-size` of their place.
- `js/user/preferences.js`: the page of the preferences (`user.html`): its tabs, Settings and
  Résumé, by the fragment of the URL (`#resume`), and `unsaved-forms.js` (`UnsavedForms`), which
  asks before losing the changes of the form of a tab. `resume-form.js` has the lists of the form of
  the résumé, whose page (`resume.html`) has its styles in `css/resume.css`.
- `js/print-button.js`: the button that prints the pages made for the paper, the résumé, the
  signature sheets of a section (`signature_sheet.html`, `css/signatures.css`), and the official
  documents of a course (`outline.html` and `syllabus.html`, `css/course-document.css`), whose main
  element has the `printable` class of `css/printable.css`, with the rules of the paper (`@media print`)
  that they share.
- `js/course/contents-table.js`: `ContentsTable`, the table of the contents of a course, a
  `TreeTable` (`templates/contents_macros.html`), in the course page and in the Exercises tab of the page of a
  student (`section/student-exercises.js`). It shows the progress of the course in the total row and
  after the title of their column (the header of the page shows the grade of the section, from the
  server), switches the deadlines between the dates of the section, the plan of the course, only for
  the professor and administrators, and the time left (`DATE_VIEWS`, `data-dates` of the table, kept
  in `localStorage`), leaves out the time and the weekday of the deadlines, or the words and the
  smallest unit of the time left, while the contents need the room (`data-date-size`), filters the
  contents by their titles and concepts, also with the links of the concepts and with the search of
  the URL (`?q=`), and sets up the deadlines that the professor of a section changes by hand
  (`course/deadline-editor.js`, `DeadlineEditor`: the fields over the cell of a deadline, which save
  themselves when the focus leaves them, the box that shifts the next deadlines, which saves only
  with its button (`shiftDays()`, `shiftedCount()`, by the rules of
  `src/courses/deadline_shift.py`), the fieldset with the date when the material opens, collapsed
  at first (both dates are `DateFields`, and only the ones that change are sent), and the cells
  that the server answers, the ones of the material, of the ones inside it, of the sections that
  contain it, and of the others that shifted). In the page of a student, the same editor changes
  the dates only for them (#234), with deadlines never before the ones of the section (`data-least`
  of their buttons).
- `css/site.css`: global layout and variables; `css/<page>.css` for page-specific styles, and
  `css/course-records.css` for the tables of courses that the résumé, the page of a user, and the
  Profile tab of the page of a student share, and `css/charts.css` for the charts per week of the
  activity of a user and of the progress of a student (`templates/chart_macros.html`), whose
  colors were checked for color blindness in the order of the columns and areas: do not change nor
  reorder them by eye.
  `.page_content`, the area of the page between its header and footer, is the container of the
  width queries of the pages: they use `@container page (width >= 640px)` and `cqw`, not
  `@media` and `vw`, so their layouts follow the room that the side panel leaves them.
  Tables of data take the `data_table` class of `site.css` (a thin frame as the cards of the
  courses, names of the columns in small capitals, and the footer, if any, on `--table-head-bg`
  with the dark text of `--table-head-text`, and rows that alternate the page and `--card-bg`,
  with light lines between them, and headers of rows marked with `<th scope="row">` in the color
  of the site); the table of the progress of a section takes the same colors, and the sections of the
  courses of the home page keep the surface of their card, so each course looks as one unit. The
  tables of the authors of problem statements keep a grid with colored headers. Tables of data
  that are searched, sorted, and split in pages in the server (`src/data_table.py`) have the
  `list_search` form above them and the `list_pages` navigation below them (`site.css`, macros
  of `macros.html`). `ListSearch` of `site.js` searches while the user types: it fetches the
  page of the search and replaces the elements of the results (the ids of the `aria-controls` of
  the form), so scripts that set up those elements listen in the `document` (e.g.
  `confirm.js`). A `list_search` without `action` filters the rows of the page
  instead, with `setupPageFilter()`, `searchWords()`, and `fold()` of `js/filter.js`, for lists
  that the page has whole: the contents of a course (`contents-table.js`), the lists of courses of
  the home page (one search at the right of their tabs, `course_search` of `macros.html`), and the
  sections of a course with more than a page of them (`courses.js`). The ones of the home page
  split their items in pages too (`PagedList` of `js/paged-list.js`), in an empty `list_pages`
  navigation whose `data-size` is the size of the pages, which the server sets
  (`COURSES_PER_PAGE`, `SECTIONS_PER_PAGE`). Search in the server only what the server splits in
  pages: each search there is a query. Cards (courses, repos, fieldsets, tables of data) share
  the frame of `--card-border` of `site.css`, and all but the tables of data its surface,
  `--card-bg`, so they stand out from the page; the cards of the courses in the home page
  (`.course_item`) and the header of the pages of a course (`.course_details`) also share their
  rules in `courses.css`, so change them there for both; the fieldsets that the professor adds on demand
  to the form of the assessment schemes take surfaces of their own (`--nested-card-bg`,
  `--rubric-card-bg`, `--scale-card-bg`, a square palette around the turquoise of the site).
  Each fieldset of a form is a card as the ones of the courses, with its `legend` as its title on
  its top border, which collapses it, and fields with thin borders (`form.css`). Write the legend
  with the `fieldset_legend` macro of `macros.html`, and name each fieldset with a class of its own
  in the page, which keeps its state; hints below the fields take the `hint`
  class, and only the main action of a form (Save, Log in) is a filled button: the others
  (Cancel, Logout) are `outline` buttons. Forms take
  the `fieldset_columns` class of `form.css` to place their fieldsets of radio buttons or checkboxes
  side by side when the window has space for them (the preferences and the form of a user for
  administrators).
  Fields that users cannot edit take the `readonly` attribute, which `form.css` shows with the
  `--readonly-bg` background of `site.css`; no class is needed. Buttons of actions take the color
  of the effect of their action (`form.css`, backgrounds in `site.css`): `confirm` (blue) saves,
  creates, or prepares something (Save, Add, Edit, Log in, Generate); `action` (green) runs
  something or delivers a result (Run, Activate, Download, Push); `reject` (orange) reverts,
  pauses, or leaves without destroying (Cancel, Suspend, Logout); `danger` (red) destroys
  something that cannot be recovered, after asking (Delete); and `neutral` (gray) helps without
  changing data (Copy). A button whose action changes with its state changes its color with a
  `data-*` attribute (e.g. `data-state="download"`), not with classes. Buttons keep their color
  when `disabled`, half transparent. Actions that repeat in every row of a list (the users of the
  administrators, the courses and sections of the home page) are `quiet` buttons: only an icon of
  the Material Symbols font (`material-symbols-outlined`), gray, which takes the color of its
  effect class under the pointer, with its name in `title` and `aria-label`, so they do not draw
  more attention than the data. Buttons with text among other content (the repos of the home
  page, Enter of the cards of the courses, and the secondary actions of forms) are `outline`
  buttons: the surface of the page with a thin border, and their text in the color of their
  effect. The button that switches the view in the header of a course shares the rules of Enter
  (`courses.css`), also over a banner, where both are filled in the light scheme.
  Messages that a script keeps showing in a page (the state of jobs, the result of the last
  action) go in a `message_log` list of `site.css`: each `li` has a `data-category` (`success`,
  `info`, `warning`, `error`) and an icon of its category before its text, which keeps the
  colors of the page. The `flash_messages` of the server, with strong backgrounds and a close
  button each, are for the messages of a request.
  Headings follow one order in every page: `<h1>` is the name of the site and each page starts at
  `<h2>`; `site.css` gives every level its look. Sections that fold are a native `<details>` whose
  `<summary>` holds only the heading of the section (`<summary><h2>...</h2></summary>`, with no
  links or buttons inside it); `site.css` draws the triangle of the site before the title. The
  course contents use the same triangle (`--arrow-expanded`, `--arrow-collapsed`).
- `img/`, `icon/`: images and SVG icons. `json/`: static data. `examples/`: files that users
  download as examples (the users to import in `/admin/users`, the academic units, the courses of a
  study plan, and the students of a section). Icons of the interface are glyphs of the Material
  Symbols font (`<span class="material-symbols-outlined">person</span>`), which `base.html` loads in every page with one
  subset of the icons that the site uses, with the axis that fills them
  (`font-variation-settings: "FILL" 1`, e.g. a star): two subsets in a page would hide the icons of each other,
  so pages do not load their own. Add new icons to its `icon_names`, in alphabetical order, or the page shows their names as text. The user
  menu of the header shows the full name of the user (or their username) and their roles, and its
  button their photo or the icon of their highest role (`data-role`), with its color.
- `initial/`: default code of each language (`solution.c`, `Solution.java`...). The server reads
  it (`ProblemLoader.default_code()`) and sends it in the `initial_code_for` of problems without
  initial code for an enabled language. `initial_code_for` has the files of each language,
  `{language: {name: code}}`, the main file first, which `problem.js` opens as a new solution.
  `problem.js` keeps the code and settings of each problem in `localStorage`, or in
  `sessionStorage` in the review of a student by their professor (`data-review`, `storage()`), so
  the changes of the professor stay in that tab and never mix with their own code. The drafts
  (the files, with the last version of the server that the browser knew and the time of their
  last edit, which tell whether a version saved in another computer is newer, their copies before
  Clear or Revert, and the arguments and input) are encrypted
  with the key of the user (`data-draft-key` of `#problem`) by `js/problem/drafts.js` (`Drafts`),
  which loads and saves them asynchronously.
- The code editor and diff view use Monaco through the `<monaco-editor>` element in
  `js/components/monaco-editor.js`, which imports Monaco from the esm.sh CDN. Its `readonly`
  attribute (and `original-editable`, the left side of a diff) tells what can be edited, also
  when it changes, and `problems.css` gives the read-only ones the background of
  `--readonly-bg`, and every one a grayer margin for the line numbers. Its context menu goes in
  the page (`useShadowDOM: false`): in a shadow DOM, the colors of the theme of Monaco did not
  reach it. Monaco does not know Alecci: `js/components/alecci-language.js` registers its
  highlighting (a Monarch port of the grammar of its VS Code extension) and the suggestions of
  its keywords.
  `js/components/lang-client.js` (`LanguageClient`) adds the suggestions and parameter hints of
  the language server (`frontend/langserv/`) for the languages in its `LANGUAGES`: `problem.js`
  creates one for the chosen language with a key from the frontend, and it talks LSP through a
  WebSocket.
- Formulas in problem statements and pages (Asciidoctor `stem`) are typeset by MathJax from the
  jsDelivr CDN, configured in `js/problem/mathjax-config.js`. Mermaid diagrams (`[mermaid]`
  blocks, which `src/content/mermaid_block.rb` marks with the `mermaid` role) are drawn by
  `js/problem/diagrams.js`, which imports Mermaid from jsDelivr only when the statement has them.
  Both look in the `statement` element, the content written by course authors, whose styles,
  with the warnings for the professor and the links to the materials before and after it, are in
  `css/content.css`, which `problems.css` and `pages.css` (the pages of courses) import.
- The `<question-form>` element in `js/components/question-form.js` is a question of a page of a
  course (`templates/question.html`, styles in `pages.css`, which imports `form.css` for its `small`
  `action` button, as high as the text beside it): it sends the form of its answer with `fetch()`,
  so the page stays (e.g. its video keeps playing), and puts in its place the question in its new
  state that the server answers as HTML, with the marks of the options (`data-status` of each `li`:
  `right`, `wrong`, or `answer`), the fields of numbers and texts (`span class="field"` with its
  `input` in the text, its `data-status` `right`, `similar`, in the dark blue of
  `--grade-similar` with the percentage of its similarity, or `wrong`, and the right answer in
  turquoise when the question closes, `span class="answer"`), and the explanations
  (`aside class="explanation"`; the ones of the options are inside their `li`, which hangs its
  radio button in its indentation, so they start below the text of the option); then it sends an
  `answer` event, which `js/page/page.js` takes to update the points of the page. In the review
  of a student by their professor, the questions are read only, and their answer keys
  (`span class="key"`) show while the `#answer_keys` button of `page.js` is pressed
  (`aria-pressed`, a rule of `pages.css`). Its matrices
  are tables (`table class="matrix"`, a row per item with its letter, a column per category, and
  each radio button labeled by its category, a `span class="category"` visually hidden in the
  table), which the component lays out with their `data-layout`: `table` while they fit in the
  question, or else `list`, a single choice per item with its categories below it, e.g. in a
  phone, again when the width of the question changes (`ResizeObserver`). A failed attempt of a
  matrix only tells how many items are right (`p class="right_count"`); when it closes, its rows
  and cells take the `data-status` of the options. A question of a survey has no marks, attempts,
  nor points, and the professor sees the results of its survey below the bank
  (`section class="survey_results"`, tables of data). Without scripts, the form posts and the
  server sends the page again. A bank with several questions shows them in an ordered list
  (`ol class="questions"`), numbered.
- `js/components/side-panel.js` (`SidePanel`, set up by `site.js` in every page) is the side panel
  of `base.html`, as the dock windows of desktop applications: buttons with `data-panel-url`
  (shown only by the script) show in it the HTML fragment of that URL, rendered by the server from
  a template, e.g. the information of a problem (`templates/problem_info.html`), and hide it when
  pressed again (`aria-expanded`); its close button and Escape hide it too. It sits beside the
  page, between the header and the footer of the site, on the side that its header chooses
  (`data-position`): `div.workspace` of `base.html` holds the page and the panel (`site.css`),
  which is sticky there, as high as the part of the window that shows the page on the left or
  right (`--visible-height`, kept by the script while the page scrolls). Its separator sets its
  width or height; both are kept in `localStorage`. Its styles, and the ones of the fragments it
  shows, are in `css/side-panel.css`, which `site.css` imports.
- The `<editor-toolbar for="code_editor">` element in `js/components/editor-toolbar.js` adds the
  editor buttons (cut, copy, paste, undo, redo, clear, revert, fullscreen), and opens and closes
  its menus (`toolbar_menu`: a button and a form of radio buttons). `problem.html` places the
  layout menu, the Save button with its result (`output#save_status`) and a dot while the
  solution has unsaved changes (`data-unsaved`; leaving the page then asks first, with the
  `unsaved_dialog` for the links of the site), the slider of the versions, and the menu of
  languages inside it. Icons come from the Material Symbols font.
- The `<tab-control>` element in `js/components/tab-control.js` is a row of tabs (the buttons of
  its `role="tablist"` child) and the panel of the selected one (its `role="tabpanel"` child),
  which the page fills on its `change` event (the change events of the fields inside it bubble
  to it too, so its listeners check that the `target` is the tab control); after adding or
  removing buttons of the tab list, the page calls its `update()`, which finds the tabs again.
  With several `role="tabpanel"` children, each tab has the panel of its position instead
  (`panelOf()`), which the tab control shows while the others are `hidden`: the lists of courses
  of the home page (`courses.js`) and the tabs of the page of a section (`section-page.js`).
  `showTarget()` selects the tab that contains the element of the fragment of the URL, and
  scrolls to it (`#assistants`, `#sharing`), and `followFragment()` keeps the selected tab in that
  fragment, for the pages whose tabs have an address. Its styles are in `site.css`.
  `problem.html` shows the test cases as its tabs, and `problem.js` adds the ones of the user
  after them, with the purple border of `--user-test`, and the buttons of the required ones that
  are missing next to the tab list (`missing_tests`), outside it: a tab list has only tabs.
  `problem.html` also shows the files of the solution above the code editor, and the windows of
  the tabs dragged out of it, tab controls with the tabs of all the files, floating or in splits
  with the code editor (see "Files of a solution" in `design/readme.adoc`). The icons of the
  files are in `img/files/`.

## Commands

Run from `frontend/`. `make lint-static` installs the tools if needed (`make dev`, which runs
`npm i`) and runs ESLint and Stylelint; it fails if either reports a problem. `make lint` also runs
Pylint on the Python code first. To run them separately:

```sh
npx eslint static/js                        # lint JavaScript (AirBnB config in .eslintrc.cjs)
npx eslint --fix static/js                  # auto-fix what is safe to fix
npx stylelint 'static/css/**/*.css'         # lint CSS (standard config in .stylelintrc.json)
npx stylelint --fix 'static/css/**/*.css'
```

`npm run lint` runs the first command and `npm run stylelint` the third. Always pass the folder:
with ESLint 8, `npx eslint` alone lints no files and exits cleanly. To see changes, run the frontend
(`make` in `frontend/`) and reload the page with the cache disabled; check the browser console for
errors and the layout at phone and desktop widths.

The tests of `frontend/tests/browser/` open the pages in a headless browser with Playwright
(`make test-browser`, see `frontend/tests/readme.adoc`): they fail if a page writes an error in the
console (an exception, or a resource that the CSP blocked). Add a test there for each change of the
behavior of a page, doing what the user does.

## Rules

### JavaScript

- Follow the ECMAScript Living Standard and ESLint with the AirBnB style guide
  (`.eslintrc.cjs`). New code must lint cleanly.
- Use `const` by default, `let` only when the binding is reassigned, never `var`.
- ES modules only: `import`/`export` with explicit `.js` extensions; no globals except the ones
  provided by external libraries (e.g. `monaco`).
- Prefer classes for page controllers (e.g. `ProblemManager`), arrow functions for callbacks,
  template literals, destructuring, `async`/`await` with `fetch`, and `===`.
- Variables, functions, and the fields of classes of the pages are in camel case, but the
  properties of the model (`vyg.js`) and the keys of JSON keep the snake case of the server
  (`result.wall_time`, `{ max_duration: 2 }`), which the `camelcase` rule of ESLint allows. A
  destructured one takes a name in camel case: `const { exit_code: exitCode } = result`.
- Comment each class field with its purpose and type (`// HTMLButtonElement`), as existing code
  does. 2-space indentation, single quotes, semicolons, trailing commas (AirBnB).
- Attach behavior with `addEventListener` from the module, not inline attributes.
- Show and hide elements with their `hidden` property (`element.hidden = true`), and keep other
  states in attributes (`aria-current`, `data-status`...) that CSS selects; do not write inline
  styles or toggle classes.

### Security

- Never insert untrusted strings with `innerHTML`, `outerHTML`, `insertAdjacentHTML`, or
  `document.write`. Use `textContent`, `createElement`, and attribute setters. Program output,
  test case data, and anything from the server or `localStorage` count as untrusted. The only
  exception is a fragment of a page that the server renders with a template from content that it
  sanitized or escaped, as the page itself: `question-form.js` parses the question that the server
  answers with `DOMParser` (which runs no scripts, and the CSP blocks inline ones) and moves its
  element into the page, `side-panel.js` the fragments of URLs of this site, such as
  `problem_info.html`, `deadline-editor.js` the cells of `deadline_cells.html`,
  `student-concepts.js` the notes of `concept_suggestions.html`, `editable-tree.js` the
  ones of `degrees.html`, `offers.html`, and `offered_sections.html`, `curriculum.js` the one
  of `curriculum.html`, and `plan-students.js` the one of `plan_students.html`. Never build
  such HTML in the client, and never parse other answers this way.
- Never use `eval`, `new Function`, or string arguments to `setTimeout`/`setInterval`.
- Do not store secrets or personal data in `localStorage`; it only holds UI preferences and drafts.
  Keep the work of a user (code, input, answers) only through `Drafts`, which encrypts it, and
  never read `localStorage` before `storage-owner.js` runs (no scripts in the head before it).
- Send state-changing requests with POST and the CSRF token that the page provides (the
  `X-CSRFToken` header, as `ProblemManager.createMessage()` does).
- Pages are served with a CSP without `'unsafe-inline'` for scripts: no inline `<script>` blocks
  or event handler attributes; put the code in a module under `js/`.
- Handle failed or slow `fetch` calls (network errors, non-2xx status, malformed JSON) and keep the
  UI usable; re-enable buttons that were disabled while waiting.
- External scripts and styles may only come from hosts allowed by the CSP in
  `frontend/src/main.py`; pin the major version (e.g. `mathjax@4`), so compatible updates
  arrive automatically and breaking ones do not.

### HTML

- Markup generated from JavaScript must be semantic too: real `button` elements for actions,
  `label`s for inputs, lists for lists, headings in order, accessible names for icon controls.

### CSS

- Responsive by default: mobile-first rules, `@media (width >= ...)` breakpoints to enhance
  for larger screens (match existing breakpoints such as `640px` when adjusting old rules),
  flexbox/grid that wraps, relative units (`rem`, `%`, `fr`, `ch`), and no fixed widths that
  overflow a phone screen. Images use `max-width: 100%`.
- The header of the site stays at the top of the window, but in the page of a problem. What sticks
  to the top of the window uses `top: var(--sticky-top, 0)` (below the header and a side panel on the
  top) or `var(--stuck-header)` (below the header), never `top: 0`, which the header covers.
- Reuse the custom properties declared in `:root` of `site.css` (`--success`, `--error`...)
  instead of hard-coding colors; add new ones there. Colors that differ in the dark scheme are
  `light-dark(light, dark)`; other values that differ, such as lengths, multiply by
  `--dark-scheme` (1 in the dark scheme, 0 in the light one), never with their own
  `prefers-color-scheme` queries, so they also follow the scheme chosen in the preferences.
- Semantic HTML with native CSS nesting, without a naming methodology such as BEM:
  - Each component has one class in snake_case (`flash_messages`, `toolbar_menu`) or is a custom
    element (`editor-toolbar`). Its rules are nested in one block of its CSS file, with a comment
    that says what the component is.
  - Its parts are selected by element and structure in nested rules (`& > header`, `& li`). Use
    `>` where the structure matters, and keep nesting shallow.
  - Name the role of the parts with a short class (or an `id` if unique), also when no CSS or JS
    uses it yet: every part that repeats among its siblings (`td class="deadline"`, `fieldset
    class="password"`) and every part whose role the element does not tell (`details
    class="solution"`). Every `div` and `span` has a class or an `id`. Before a class, look for a
    more specific semantic element: `dl` for pairs of names and values
    (`<dt>Code</dt><dd>test101</dd>`, laid out with a grid of two columns), `ul` for lists (also of
    cards), `figure`/`figcaption`, `output`, `time`, `address`. CSS and JS prefer these names over
    positions (`.progress`, not `td:last-child`). Select a part class only inside its component
    (`.course .contents`), never alone, and do not use names that Asciidoctor or Markdown generate
    (`title`, `content`, `paragraph`...): statements keep their classes, so they would get those
    styles.
  - States are standard or `data-*`/`aria-*` attributes, not classes: `hidden`, `disabled`,
    `open`, `aria-expanded`, `aria-current="true"`, `data-status="passed"`,
    `data-category="error"`.
  - The shared variants of buttons and the shared layouts `data_table`, `list_search`,
    `filtered_table`, and `list_pages` (`site.css`) and `fieldset_columns` (`form.css`) are the
    only extra classes. Variants of buttons: `button` (a
    link that looks like a button), `small`, `quiet` (an icon without background), `outline` (a thin border), and the
    colors `confirm`, `action`, `reject`, `danger`, and `neutral` (`form.css`).
  - Kebab-case only for classes of external libraries (`material-symbols-outlined`).
  - Avoid styling by `id` and avoid `!important`.
- Stylelint (`no-descending-specificity`) asks for the less specific selectors first. When it
  complains about selectors that never match the same element, reorder the components instead of
  splitting them; a rule that must win over another should do it by specificity, not by order.
- Each animation (`@keyframes`, `transition`) goes in the CSS of the component it animates;
  only animations shared by several pages go in `site.css`. The `prefers-reduced-motion` rule of
  `site.css` stops all of them for users who ask their OS to reduce motion (it is the only place
  that needs `!important`), so do not repeat it per animation.
- Keep sufficient color contrast and visible focus styles for keyboard users.
