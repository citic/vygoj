# VygOJ frontend (server side: Flask + Jinja2)

The frontend is the web application used by students, professors, and administrators. It serves
courses and problems, authenticates users, logs activity, and forwards code submissions to one of
the configured backends (`BACKENDS` in `config/config.py`). It never runs user code itself.

Client-side code lives in `static/` and has its own `static/CLAUDE.md`.

## Layout

- `src/main.py`: Flask app, security headers (Talisman CSP), config, database setup, routes, but
  the ones of the academic units (`src/units/unit_routes.py`).
- `src/settings.py`: `load_settings()` loads `config/defaults.py` and then `config/config.py` (or
  the file of `VYGOJ_CONFIG`), for `main.py` and for `src/gunicorn_conf.py`. The checks of the
  settings raise `SettingsError`, which stops the frontend with only its message
  (`show_settings_errors()`, installed by `main.py`).
- `src/gunicorn_conf.py`: settings and hooks of gunicorn (`make server`, `make service`), run in
  its master process, which does not load the app: `graceful_timeout`, so a stop waits for the
  runs in progress (`Limits.max_backend_wait()`), the marker of the running server
  (`when_ready`), and the `stop` event of the activity log and the removal of the marker
  (`on_exit`). Keep it free of imports that open connections or start threads: its modules load
  before gunicorn forks the workers.
- `src/server_marker.py`: `ServerMarker`, `DATA_FOLDER/running.json`, which gunicorn writes when
  it listens and keeps locked with `flock` while it runs; a stop in order removes it. A marker
  without its lock is a frontend that did not stop in order, which `manage.py check-backends`
  takes and reports (see "Stops of the frontend" in `design/readme.adoc`).
- `src/users.py`: users (`User`, their roles, `has_role()`, and the size of their student repo,
  stored after each run or save), the end of their sessions (`end_session()`, which asks the browser to
  delete the data of the site with `Clear-Site-Data`), their progress (`Progress`: a grade per
  material of each section of a course, by its code, replaced in one statement), the limits of
  login attempts (`LoginAttempt`), the language of the interface, and `require_login()`, which
  sends visitors without session who open a page of a course to the login.
- `src/pictures.py`: the pictures that browsers send, for the avatars and the logos of the academic
  units: `open_picture()` bounds each one before it decodes it, and `encode_picture()` writes it
  again in AVIF, so never store the bytes that a browser sent.
- `src/avatars.py`: the avatars of the users, the photo that each one chooses in their preferences
  (`UserForm` of `users.py`, `static/js/user/avatar-editor.js`), in AVIF, in two sizes, in the
  `avatar` folder of the user (`make_avatar()`). The `avatar_guid` column of `users`, a new one
  for each photo, names its files and its URL (`avatar_url()`, also a
  global of the templates); `User.set_avatar()` replaces it, and its caller deletes the old files
  after the commit. Only logged users get them (`User.get_avatar()`). Show them with the `avatar`
  macro of `macros.html` (see "Avatars" in `design/readme.adoc`).
- `src/resumes/`: package with the résumés of the users (#241, imported as `resumes.resume`...),
  see "Résumés" in `design/readme.adoc`. Their content is personal data: never log it.
  - `resume.py`: `Resume` (`resumes` table), what each user wrote, in a JSON column (`FIELDS`),
    without empty values, the order of its entries with dates (`entry_order()`), and with whom
    they share it: its public link (`public_guid`), and the roles of the users of VygOJ who see it
    in the page of the user (`shared_roles`, `is_shared_with()`), with what each page shows
    (`SHOWN_COLUMNS`, `public_content()`, and `shared_content()`, never with the phones and
    address).
  - `resume_form.py`: `ResumeForm`, its form, with a row per item of its lists, their limits and
    checks (plain text, `check_website()` of `forms.py` for the links), and with whom the user
    shares it, and `LinkForm`, the buttons of its public link, which act at once.
  - `course_records.py`: the courses that VygOJ adds to a résumé, never stored in it: the ones
    that the user took (`courses_taken()`, with the grade only of the sections that ended), the
    ones that they taught (`courses_taught()`, only the sections with students), and the sections
    where they were assistants (`assistantships()`, entries of their work experience).
  - `resume_view.py`: `resume_view()`, the résumé as `templates/resume.html` shows it, with links
    to the courses taught only for the logged users who may enter them (`course_urls()`). The
    tables of the courses are in `templates/record_macros.html`, which the page of a user shares.
  - `resume_controller.py`: `ResumeController`, the Résumé tab of the preferences
    (`templates/resume_macros.html` in `user.html`; `main.py` gives its `tab()` to
    `UserForm.show_form()`, since `users.py` cannot import it), the page of the résumé, the one for
    the users with whom it is shared (`show_shared()`, checked by `UserAccess.sees_resume()`), and
    its public page and photo, which visitors open with the link (`find_public()`). A new field of
    the résumé goes to those pages too: think whether it needs a box. Never log the guid.
- `src/profiles/`: package with the page of each user for the others (`/user/<id>`,
  `templates/user_page.html`), see "Page of a user" in `design/readme.adoc`.
  - `user_access.py`: `UserAccess`, what the logged user may see of another one: everything for
    themselves and administrators, the data of a student for the professors of their sections, and
    the name, photo, and courses of an active professor for everybody. `UserAccess.find()` stops
    the others with 403, the same answer as for an id that no user has. Never show data of a user
    without asking it.
  - `user_page.py`: `UserPageController`, the page.
  - `student_profile.py`: the Profile tab of the page of a student of a section, with the same data
    for their professor (`student_profile()`), and the breadcrumbs of the résumé that opens from it
    (`profile_breadcrumbs()`).
  - `user_activity.py`: the activity of the user in the page (#226): `activities()`, a chart per
    week for each section that the logged user may see, with the median of the section, which the
    students never see, and one of all VygOJ for the user and administrators. `activity_chart.py`
    computes the geometry of the charts, which `templates/activity_macros.html` draws in SVG. See
    "Activity of the users" in `design/readme.adoc`.
  - `progress_charts.py`: the charts of the progress of a student in a section over its weeks
    (#226): `MasteryChart`, how many concepts they master, by level and criterion of the rubric,
    and `GradeChart`, their grade and what each component of the assessment scheme adds to it, from
    the same `StudentConcepts` and `StudentTasks` as the grade of the pages. They tell grades: only
    the student and the professor of the section see them, not the administrators. It cannot
    import `course_controller.py`, which imports it. See "Progress of a student" in
    `design/readme.adoc`.
  - `week_chart.py`: `WeekChart`, the weeks, axes, and sizes that every chart per week shares, and
    `area_chart.py`: `AreaChart`, the base class of the charts of stacked areas, which
    `templates/chart_macros.html` draws in SVG with the styles of `static/css/charts.css`.
- `src/user_sessions.py`: `UserSession` (`user_sessions` table), a row per login of a user in a
  browser, whose `session_guid` the cookie keeps: `refresh_session()` of `users.py` ends the
  sessions without a row and the expired ones (`expired()`: `SESSION_IDLE_MINUTES` without
  activity, or `TRUSTED_SESSION_DAYS` without use if the user trusts its computer, with a
  permanent cookie), keeping the data of the pages in the browser for the latter, and writes
  their last activity (`touch()`, not for `PASSIVE_ENDPOINTS`); `trust_current()` saves the
  trust of the computer of the session with the preferences (`UserForm` of `users.py`);
  `SessionController` ends the other sessions of the user from the list of their preferences,
  and answers the signals of activity of the pages (`static/js/session-activity.js`, every
  `activity_interval()` seconds at most) (see "Sessions" in `design/readme.adoc`).
- `src/browser_storage.py`: what keeps the data of a user in the browser from other users of it:
  `storage_owner()`, the owner of the data, which the pages of logged users tell
  (`data-storage-owner` of `base.html`, checked by `static/js/storage-owner.js`), and
  `draft_key()`, the key of the drafts of solutions that the problem page encrypts
  (`static/js/problem/drafts.js`), both HMACs of the username with `SECRET_KEY` (see "Data in the
  browser" in `design/readme.adoc`).
- `src/config_file.py`: `ConfigFile`, the base class of the configuration files of course repos:
  `load()` finds the first of `vygoj.json`, `vygoj.yaml`, `info.json`, and `info.yaml` in a
  folder of a commit (`GitTree`), reads it bounded (`read_object()`, which also reads the files
  that the catalog includes), only if it is a regular file, parses it as JSON or as YAML without
  aliases (only JSON values), and gives the object to `interpret()`,
  which each subclass implements; the values it skips are kept in `warnings`. The questions of
  pages are not in configuration files, but in AsciiDoc (`src/pages/question_reader.py`).
- `src/courses/`: package with the courses (imported as `courses.repo_course`...).
  - `home_page.py`: the home page (`get_index()`): the study plans of the student
    (`students/student_plan.py`), and the cards of the courses of each list (prepared, taught
    sections, coordinated, enrolled, complementary, free, and available), `section_entries()`. It is apart from
    `course_controller.py`, which cannot import the stored grades (`course_grade.py`).
  - `course_controller.py`: `CourseController` lets only the professors, students, and administrators
    enter a course (`find_course()`) in the version that each one sees (the owner of its repo the
    main branch, students and the other professors the commit of their section), with the code of
    the section of their solutions and grades (`find_course_version()`: the one of their section, or
    `NO_SECTION_CODE`; `course_view()` decides both without loading the course, and
    `section_code_of()` gives the code for the activity log), and caches each version by the row of
    its repo, its commit, and the place where it is taught (`outlines/course_place.py`), which gives
    its concepts, read from that commit of the clone (`CourseRepo.read_catalog()`), with its
    commit and repo in the `commit` and `repo` of the `vyg.Course`. The course page
    (`get_course()`) has the grade of the user in their section in its summary (`grade_of()`, by the assessment scheme of the
    section, also in the card of the course in the home page, `course_grade()` of `home_page.py`),
    and the tabs
    Exercises, its contents, Concepts, the concepts of its map with the assessments of the user,
    read only, only when the map has concepts, and Others, the components of tasks of the scheme of
    the section with the grades of the user (`StudentTasks`), read only, only when it has some with
    tasks. `shown_version()` gives the version of the problems and pages, the one of the
    section that a professor or an administrator chose (`?section=<id>`, #237), or of the repo
    (`?repo=<id>`, #176): never find it in another way, but for their media files, whose URLs have
    the commit (`file_version()`).
  - `course_viewer.py`: `CourseViewer`, which versions of the course of a name the logged user sees
    without being its student (#176), in every repo that has it, where a version is a
    `CourseSection` or the last pull of a `RepoCourse`: the owner of a repo and administrators its
    last pull, the drafts, and every section, and the other professors only the versions of the
    sections that they teach. `hides_drafts()` is the rule of the drafts, and `owns_version()`
    tells whether a loaded course is of a repo of the user. The repo of a course never tells who
    teaches its sections: ask `CourseSection.is_taught_by()` (`SectionController.own_section()` in the requests)
    before showing data of students (see "Professors of a section" in `design/readme.adoc`).
  - `repo_course.py`: courses are in version control, and the database has the courses found in the
    repos: `RepoCourse` (`repo_courses` table: name, professor repo, commit of the last pull,
    hidden; prepared courses are the visible ones; several repos may have a course of the same
    name, `RepoCourse.named()`, which is the same course for its students: find what they do by
    the name and the code of the section, and the files by the row, see "A course in several
    repositories" in `design/readme.adoc`), and `parse_courses()`/`sync_courses()`, which
    turn the configuration file of a clone into rows after each clone or pull (see "Professor
    repositories and courses" in `design/readme.adoc`), with the `locales` of each course
    (`read_locales()`: the natural languages of its texts, the main one first, which the
    `content_lang()` macro of `macros.html` puts in the `lang` attribute of its titles and
    statements; its programming languages are `languages`). `parse_courses()` first checks the
    fields that the entries of courses and sections set for their problems
    (`check_course_defaults()`), and keeps their warnings in those materials (see "Fields for the
    problems of a course"), and joins the `media_url` of each entry to the one of its parent
    (`check_media_url()`). A change of the fields of the catalog changes
    `tools/schemas/course.schema.json` too, and one of its includes
    `tools/schemas/catalog.schema.json` (`tests/test_schemas.py`). It reads the concept maps of
    all the courses (`parse_course()`) and links none, since the linked maps of a catalog with
    thousands of courses would take gigabytes: `load_course()` links the one of its course. The
    credits and requisites of a course are in the study plans, never in the catalog.
  - `course_section.py`: the sections of the courses: `CourseSection` (`course_sections` table:
    duration, weeks, optional year, term, dates, who offers it (`section_unit.py`), campus and its
    code, number, modality, enrollment methods and password, cost, the commit that it shows, and its
    assessment scheme), always of an offer (#257, only `new_section()` of
    `src/offers/offered_course.py` makes them), `section_code()`, the code of a section (e.g.
    `2026b11002`) that names the folders of the solutions of its students, unique among the sections
    of the name of the course (`course_name`, which the section copies when it takes its `course`:
    never set `course_id`), `with_version()`, the URL of a course, problem, or page that keeps the
    section or repo that its professor chose (`CourseController.chosen_version()`), and so its
    version: use it, or `version_args()` with `url_for()`, also in the templates, for the links
    between a course and its materials and for the URLs below the one of a material, `Enrollment`
    (`enrollments`: a row per user and section, several of a course if the user repeats it), and the
    rules of the students who repeat a course (#93): `overlaps()`, the sections whose periods share
    a day, `excludes()`, the ones that nobody takes at once, both indefinite or none
    (`Enrollment.find_overlap()`, checked by `Enrollment.add()`), and `current_section()`, the last
    one that started. Ask `Enrollment.exists()` whether a user is a student of a section, never
    `StudentSections`, which leaves out the ones that they took before. The rows of the students who
    withdrew stay (`withdrawn_at`, #97): every query of the students of a section needs
    `Enrollment.is_active()` (see "Students who withdraw" in `design/readme.adoc`).
  - `section_period.py`: `SectionPeriod`, the part of `CourseSection` about its dates: whether it
    started, ended (`last_day()`, its end date or the day before its archive date), is archived
    (`is_archived()`, #96), or was archived before its end (`closed_early()`, #97), and
    `overlaps()`.
  - `section_removal.py`: `SectionRemovalController`, the page that deletes a section without work
    of its students, or archives it (`/section/<id>/delete`, `/section/<id>/archive`, #97), for its
    professors, who only archive it, administrators, and who heads a unit that offers it
    (`find_section()`), and the last two never see who the students are. `section_work.py`:
    `own_workers()`, who has work that is only in the section, `SectionWork`, what the page shows,
    `delete_section()`, which every deletion of a section calls, and `delete_work()`, the rows kept
    by its code: a new table with rows by section code goes there too (see "Closing a section" in
    `design/readme.adoc`).
  - `section_audience.py`: `SectionAudience`, the part of `CourseSection` about whom it is for (#260):
    its `kind` (`regular`, `complementary`, or `free`, a copy of the one of its offer), the careers
    that it is reserved for (`reserved_degrees`, the `section_degrees` table), and its list in the
    home page (`home_list()`). Ask `is_extracurricular` for what the complementary and free
    sections share, and `enrolls_by_plan` whether the study plans tell who enrolls, so the section
    has neither self-enrollment nor password (see "Enrollment by study plan" and "Reserved
    sections" in `design/readme.adoc`).
  - `offered_section.py`: `OfferedInTerm`, the part of `CourseSection` about the offer of an
    academic unit that made it (#249), never null: its offer, course in the institution, virtuality,
    room, and lessons, and the professors of every section (`SectionProfessor`, #176), all with the
    same permissions, whoever owns the repo of the course. The sections of an offer in preparation
    do not exist out of it: `CourseSection.find()` never returns them, and a query of sections must
    leave them out (`shown_condition()`). The complementary and free sections (`kind`) are never
    mixed with the other ones of their course: find the sections or the team of a course in a term
    with `in_term_of()`, never only by the year and term. One of them without professors is
    `is_self_taught`: nobody assesses its students, and who coordinates its course configures it
    (see "Sections without a professor" in `design/readme.adoc`). What the unit decides is never in
    the form of the professor, only in a note above it. They never leave the offer, which is not
    deleted nor unpublished while they have students (`is_used()` of `section_roster.py`), and
    students enroll by themselves only once a professor saved their settings (`configured`), and
    only if `students/admission.py` lets them.
  - `section_repository.py`: the repo of a section (#176), which its professors choose among their
    own ones with the code of its course (`available_courses()`), or none: `course` and `commit` are
    None then, so never read `section.course` without asking, take the name of the course from
    `section.course_name`, and its contents from `CourseController.section_course()`, which gives an
    empty course. `repo_changes()` tells what the students would lose with another repo, and
    `show_repo()` changes it (see "Repository of a section" in `design/readme.adoc`). A new section
    of an offer takes the settings, repo, and assessment of its team with `join_team()`, and
    `suggest_modality()` follows the changes of its professors until somebody configures it.
    `section_schedule.py`: the lessons (`section_lessons` table), `parse_schedule()`, which reads
    the text that people write (`K-V 17-18:50` is Tuesday and Friday), and `write_schedule()`.
  - `section_unit.py`: `OfferedByUnits`, the part of `CourseSection` about who offers it: its
    institution (`institution_id`, never null), whose calendar gives the weeks without lessons, and
    the academic units of it that offer the section, in order, the main one first (`unit_ids`, rows
    of `SectionUnit`, the `section_units` table), for now only the one of its offer. Show them with
    `offering_units()` or `place()`.
  - `instructor.py`: `course_instructors()`, a global of the templates, the instructors that the
    header of a course and its card show: the `authors` of its catalog, with the names of the
    accounts of their emails, only the ones of professors, and links to their pages, or the
    professors of a section without a repo. A page with
    many courses calls `load_instructors()` first, which finds them all in one query.
  - `student_sections.py`: `StudentSections`, the sections of a course where a user is enrolled: the
    ones that they take at once (`at_once`: an indefinite one and the one of a term, #244), the one
    that they see (`shown`), which they choose with `enter()` (`POST /section/<id>/enter`,
    `entered_at` of `enrollments`), and the next one. `CourseController.course_view()` takes the
    section of a student from it: never find it in another way (see "Two sections at once" in
    `design/readme.adoc`). `SectionChoiceController` also withdraws the students who enrolled by
    themselves (`leave()`, `POST /section/<id>/leave`, the `course_withdraw` event).
  - `other_version.py`: `OtherVersion`, the version of a problem or page in the other section of a
    student who takes two at once, where what they solve also counts, or the `obstacle` why it does
    not (its dates there, a missing material or draft, which read the same...).
    `other_problem()` and `other_page()` of the controllers compare how both versions are graded
    (`share()`) and store the work in both sections (see "Work in both sections" in
    `design/readme.adoc`). Its base class, `ComparedVersion`, is also the one of `ChosenVersion`.
  - `chosen_version.py`: `ChosenVersion`, a problem or page in the version of the section or repo
    that its professor or an administrator chose, compared with their usual one, the one that they
    see without choosing, whose solution, grade, and answers they keep for every version: what they
    solve changes them only if both are graded the same (`chosen_problem()` and `chosen_page()` of
    the controllers), and `chosen_notice` of `macros.html` tells it (see "Version of a section" in
    `design/readme.adoc`).
  - `assessment_scheme.py`: `AssessmentScheme` (`assessment_schemes` table: an optional name,
    unique without regard to case, a description, whether it is `nested`, its owner, the only one
    that changes it, a section or a team, `TeamItem`, and the lock minutes of the assessments of
    concepts), which each section has, and its `AssessmentComponent` rows (`assessment_components`:
    position, kind, weight, and description of each component of the grade, at most
    `MAX_COMPONENTS`: the exercises and concepts of the catalog first in the scheme of a
    section, the latter with their rubric (`rubric_id`, none for the one of VygOJ), then the
    components that the professor adds, with their name: components of assessment tasks, with their
    number of tasks and how many count, graded with a score each, with a scale of levels
    (`scale_id`), or with a rubric (`rubric_id`, `rubric.py`), whose grades are in `task_grade.py`,
    and components of a scheme, broken down by a nested scheme, `breakdown_id`);
    `walk()` gives the schemes of its tree, at most `MAX_DEPTH` levels. What only reads a scheme is
    in its base class, `SchemeTree`, as the scheme of a section with its own breakdowns
    (`section_breakdown.py`); grades and achievements
    are computed from it each time, so a change applies to every section that uses it at once
    (#229, see "Assessment schemes" in `design/readme.adoc`).
  - `scheme_owner.py`: `SchemeOwner`, who makes and changes the schemes, rubrics, and scales of a
    section: the section, or its team once somebody coordinates its course (#176), whose sections
    use the same rows, not copies. Ask `may_change()` before a change of one: it is read only while
    it grades a section that the logged user does not configure. `apply()` gives them to the team
    (see "Assessment of a team" in `design/readme.adoc`).
  - `scheme_tree.py`: the trees of the schemes, which several sections may share:
    `SchemeGraph`, the schemes of a tree as a change would leave them, checked (no cycles, at
    most `MAX_DEPTH` levels and `MAX_BREAKDOWNS` nested schemes, a nested scheme once in a tree),
    `lost_grades()`, the components with grades that a change would take out of the tree of a
    section, `sections_using()`, `available_schemes()`, the schemes with a name that a
    professor may choose for a section, the ones of the sections that they teach and of the teams
    of its course in any term (`available_condition()`), `name_taken()`, and `remove_unused()`,
    which deletes the schemes without name of some sections or teams that a change left unused, or
    the ones that a deleted section or team left without owner (`delete_unused_schemes()` of
    `rubric.py` deletes these, with their rubrics and scales).
  - `rubric.py`: the scales of levels and the rubrics that grade the tasks of components of
    tasks, a scale as a rubric of one criterion (`Scale.score()`), a rubric by criteria (#229):
    `Rubric` (`rubrics` table) and its `RubricCriterion` rows (`rubric_criteria`: name,
    description, weight, and scale, at most `MAX_CRITERIA`), whose `score()` sums the weights of
    the criteria × the fractions of their values, and `Scale` (`scales`), discrete or continuous,
    and its `ScaleLevel` rows (`scale_levels`: name, value, and descriptor, `MIN_LEVELS` to
    `MAX_LEVELS`), which check the values of the criteria and of the tasks (`check_value()`) and
    give their levels (`level_of()`); owned by the section that made them or by its team, with
    optional names unique without regard to case, as schemes (`available_items()`,
    `item_name_taken()`, `remove_unused_items()`), and locked once they graded a task or a concept
    (`used_ids()`): only their names and descriptions change then. The rubric and the scale of
    VygOJ (`builtin()`, `provided` rows, stored in English by a migration) are read only, for
    every course, and shown in the language of the user (`shown()`, `BUILTIN_TEXTS`);
    `concepts_rubric()` gives the rubric of the concepts of a scheme (see "Assessment schemes" in
    `design/readme.adoc`).
  - `rubric_form.py`: the rubrics and scales of the form of the schemes (`rubrics` and `scales`
    of `AssessmentForm`, by their refs: `r<id>` or `rn<k>`, `l<id>` or `ln<k>`): `RubricItems`
    checks them (`SchemeOwner`, rows, weights, values, names, and locks) and stores them, and
    `RubricFieldsets` gives their fieldsets as the page shows them, after the schemes, with the
    options of the breakdowns (scales and rubrics) and of the scales of the criteria. `ScaleForm`
    takes the kind of a scale from its _Continuous scale_ box (`continuous`, `kind()`).
  - `assessment_form.py`: `AssessmentForm`, the form of the schemes of the tree of the scheme of
    a section in the Assessment tab of its page (`templates/section_assessment.html`): the
    scheme of the section and its nested schemes (`breakdowns`, a `BreakdownForm` each, by their
    refs: `s<id>` of a stored scheme, `n<k>` of a new one, `n0` of a copy of the scheme of the
    section), applied at once (`store()`), each one
    a `SchemeEntry` with its components, a `FieldList` row each whose kind comes from its position
    in the catalog or else from its breakdown (`keep_unsent_breakdowns()`: by the component id
    when the page does not send it), their rules (`check_components()`: names, tasks, breakdowns
    of the list, weights that sum 100), the tree (`check_tree()`, `SchemeGraph`), who changes the
    schemes (`check_schemes()`, `form.owner`, a `SchemeOwner`) and their names (`check_names()`),
    the rubric of the concepts, which cannot change once a section assessed concepts with values
    (`concepts_locked()`, `check_concepts_row()`), and the components with grades in their tasks in
    any section, which are not removed, nor change their breakdown, nor lose their graded tasks, nor
    count fewer of their best ones, nor leave the tree of a section with their grades
    (`check_grades()`); `SchemeFieldsets`, the schemes as the page shows them, in the order of the
    tree, read only the ones that the professor may not change, with the options of the breakdowns
    and the components with grades, and the rubrics and scales of the tree (`rubric_form.py`);
    `choosable_roots()` and `scheme_errors()`, the schemes with a name that a section, or a team,
    may use instead of its own, and why it cannot; and the number of tasks of the components of the
    catalog in the course (`course_counts()`, `catalog_counts()`).
  - `section_team.py`: `SectionTeam`, a section with the ones that share its settings, all the ones
    of its course in the term and of its kind (`in_term_of()` of
    `offered_section.py`), if somebody coordinates it (#176), or only itself, and what the
    logged user may do with it: `teaches` (its professors, who see its students), `coordinates`,
    `sees_grades` (the coordinator with the permission to see the grades of the sections that they
    do not teach, and `grades_viewer`, whom the notices of the section name, #255),
    and `may_configure` (the coordinator, or its professors without one), which the settings, the
    assessment, the update, and the archive ask. `find()` stops the others, and locks the team
    before a change (`lock_teams()`, after the units, if both). A new setting goes to
    `SHARED_FIELDS`, the same in all the sections, or to `OWN_PERIOD_FIELDS`, or is of each section,
    as the password, which who coordinates only sees in a section without professors
    (`sees_password`, see "Settings of a team" in `design/readme.adoc`).
  - `team_membership.py`: `TeamChange`, the sections that their unit takes out of the team
    (`in_team` of `offered_section.py`, #255) or puts there again: out of it, `SectionTeam` has only
    the section, as without a coordinator. Ask `SectionTeam`, never `find_teams()` alone, who
    coordinates a section. `scheme_copy.py`: `SchemeCopy`, the copies of the schemes, rubrics, and
    scales that the section shared, and `move_grades()`, which gives the grades of its tasks to
    other components: a new table with ids of components goes there too, or moves its rows as
    `TaskDates.move()`, and log the ids
    (`moved_components`), which `make activity` needs (see "Sections out of the team" in
    `design/readme.adoc`).
  - `section_breakdown.py`: `SectionBreakdown` (`section_breakdowns` table), how a section breaks
    down a component that who coordinates its course left out of the team (`in_team` of
    `assessment_components`, #255), and `section_scheme()`, the scheme of a section with its own
    breakdowns: read the scheme that grades the students with it, never from
    `section.assessment_scheme`, which has the ones of the team. `component_change.py`:
    `change_breakdown()`, the professor who takes the breakdown of a component for their section,
    with its grades, or uses the one of the team again (see "Components out of the team" in
    `design/readme.adoc`).
  - `section_form.py`: `SectionForm`, the form of the settings of a section (`of_team()`), only what
    its professors decide (`SETTINGS`), with the fields that the logged user cannot change read
    only, whatever a request sends (`fix()`).
  - `section_settings.py`: `save_settings()`, which stores that form in every section of the team or
    in none (`SettingsChange`), after a confirmation of what it changes for the students of each
    group of sections (`confirm_settings()`, `period_changes.py`, `section_repository.py`,
    `templates/section_dates.html`), and logs each one.
  - `section_update.py`: `SectionUpdateController`, the update of a section, with the ones of its
    team that show the same repo, to the last pull, confirmed first when the changes of its pages
    affect answers of its students or when its dates change (`update_changes()`,
    `templates/section_update.html`, `pages/page_changes.py`, `date_changes()` of
    `material_dates.py`), which goes back to the home page or to the page of the section
    (`return_to=section`).
  - `section_controller.py`: `SectionController`, the page of a section for its professor
    (`templates/section.html`), with the progress of its students in the exercises, in the concepts,
    and in the tasks of the other components of its scheme, in tabs, with four more tabs: Students
    (`section_roster.py`), Settings, the form of the section, Letter, the texts of the letter to its
    students (`src/syllabi/`), and Assessment, the form of its schemes (`apply_assessment()`,
    `POST /section/<id>/assessment`, applied to every section of its team (`scheme_owner()`), logged as `assessment_apply` for each one, with a warning of the other
    sections that use the changed schemes, rubrics, and scales), the scheme with a name that the URL
    shows read only (`?scheme=<id>`), which the section uses with `use_scheme()`
    (`POST /section/<id>/assessment/use`), and the check of the names of the schemes, rubrics, and
    scales while the professor types them (`GET /section/<id>/assessment/name`, by the kind of their
    ref) (`static/js/section/section-page.js`, `section.js`, and `assessment.js`), only its settings,
    assessment, and letter for who coordinates its course without teaching it (`coordinator_page()`), the
    grades of its students, in a page of their own, if they may see them (`show_grades()`,
    `GET /section/<id>/grades`, the `grades_view` event, #255), and
    the enrollment in open sections (from their start date, password limited as logins).
  - `office_hours.py`: `OfficeHoursController`, when and where each professor of a section receives
    its students (#262, `OfficeHours` and `office_place` of `offered_section.py`), which each one
    writes for themselves, also in a coordinated course, with the form of `office_hours_form.py`.
  - `task_dates.py`: `TaskDates` (`task_dates` table), when the assessment tasks of each section
    start and end (#262), which only inform: nothing closes, and a late task keeps its grade.
    `task_dates_form.py`: `TaskDatesForm`, its form in the Others tab of the page of the section,
    and `task_dates_controller.py`: `TaskDatesController`, which stores them, only for its
    professors, also in a coordinated course, logged as `task_dates` (see "Dates of the tasks" in
    `design/readme.adoc`).
  - `section_assistant.py`: `SectionAssistant` (`section_assistants` table), the users whom the
    professors of a section name as its assistants (#243), with a copy of the section for their
    résumés (`section_copy()`, made again by `refresh()` after a change of the section), which
    stays when the section is deleted (`section_id` null). It gives no permissions: never check
    them with it without the approval of the developer. `assistant_controller.py`
    (`AssistantController`) adds and removes them in the Settings tab of the page of the section
    (the `section_assistant` event), see "Assistants of a section" in `design/readme.adoc`.
  - `class_list.py`: `read_class_list()`, the students of the list that a professor adds to a
    section (#93), a file or a text, by the names of its columns (`COLUMNS`), also the class lists
    of the University of Costa Rica, or only by its emails. A student has a single student code in
    an institution: two different ones in the list (`student_codes`) are a mistake, which rejects
    them.
  - `section_roster.py`: the Students tab of the page of a section
    (`templates/section_students.html`): `SectionRoster`, its students, with their last activity
    in the section (`daily_activity.py`), and pending invitations (`rows`), also with the ones who
    withdrew (`table_rows`), `RosterChange`, which enrolls the students of a list who have an account and invites the others,
    and `has_student_work()`, whether the code of the section is locked. `roster_controller.py`
    (`RosterController`) adds, only with manual enrollment, and withdraws them (the
    `section_student` event), see "Students of a section" in `design/readme.adoc`. The student code
    (`student_code`, e.g. the carné) is of the enrollment or invitation, not of the user, who has
    one in each institution. It is personal data, only for the professor: never log it.
  - `signature_sheet.py`: the signature sheets that the professor prints from that tab, for the
    students to sign by hand (`GET /section/<id>/signatures`, `RosterController.show_signatures()`,
    `templates/signature_sheet.html`): `SignatureForm`, their fields, in the URL, all optional,
    `signature_rows()`, which never leaves out a student, and `signature_header()`, with the logos
    of the institution and of the units (`unit_logos()`). Nothing of them is stored, see "Signature
    sheets" in `design/readme.adoc`.
  - `section_invitation.py`: `SectionInvitation` (`section_invitations` table), the emails that
    will be enrolled in a section when their owners log in: `accept_invitations()`, which
    `after_login()` calls (`src/login_tasks.py`). Professors never create accounts: keep it so.
  - `section_calendar.py`: `SectionCalendar`, the calendar of a section, which turns the `start` and
    `finish` of the materials of its course (weeks, e.g. `4` or `4 wed`, or days, `time_unit` and
    `duration` of the course, #214) into dates (`material_dates()`, the half-open interval
    `[start, finish[`), skipping the weeks with at least `SKIPPED_WEEK_DAYS` days without lessons in
    the calendar of the institution of the section (`is_skipped()`), the check of the settings of
    the calendars, `form_calendar()`, the calendar of the institution of a section for the estimate
    of the end date in its form (`static/js/section/lesson-calendar.js`, which skips the same weeks:
    change both at once), `add_days()`, a moment some days later or earlier at the same time of the
    day in `TIME_ZONE`, and `today()`, the current date in it: use it instead of
    `datetime.date.today()` with the dates of the sections (see "Dates of the contents" in
    `design/readme.adoc`).
  - `calendar_changes.py`: `calendar_changes()`, what a new calendar of an institution changes in its
    sections: the dates of their contents, and the closed ones that would open again.
  - `period_changes.py`: `period_changes()`, what the start date and end date of the form of a
    section, or another repo, change in the dates of its contents, and the ones that would
    open again or close, only when a student has progress in it (`has_progress()` of
    `section_progress.py`, #238), and never for only the start date of an indefinite section.
  - `date_rules.py`: `DateRules`, when the materials of a version of a course open and close in a
    section, by hand or from its calendar: the nearest date to each problem or page wins
    (`nearest_start()`, `nearest_finish()`), and each section of the contents without a deadline by
    hand has the one of its last exercise (`finish()`, `activities()`).
  - `material_dates.py`: `CourseDates(DateRules)`, the dates of the materials of a version of a
    course as the pages show them (`ShownDates`, with their state): the ones of a section, or the
    weeks of the plan of the course for its professor, who sees the course without a section or as
    the one that they choose (`?section=<id>`, `CourseController.page_version()`), how close their
    deadlines are (`URGENCY_LEVELS`, the same as `static/js/material-dates.js`), what students may
    do now with a material (`access()`), the deadlines that changed without the date when their
    material opens (`keeps_start()`), `date_changes()`, the ones that change with the update of a
    section, the calendar of its institution, or its own dates, and `access_changes()`, the
    problems and pages that other dates open again or close now.
  - `student_dates.py`: `StudentDates(CourseDates)`, the dates of a student with extensions (#234),
    over the ones of their section: nothing closes before it, and only what the professor opens
    earlier for the student (`early`) opens before it. `dates_for()`, the dates that a user sees,
    and `student_extensions()`, the problems and pages that close later or open earlier for each
    student of a section, with their state (`extension()`). Take the dates of a student from them,
    never from `CourseDates`, which has the ones of the section (see "Extensions for a student" in
    `design/readme.adoc`).
  - `student_deadline.py`: `StudentDeadline` (`student_deadlines` table), the dates that the
    professor of a section sets for a student, with the columns and statements of `DatesByHand` of
    `section_deadline.py`, and `early`, a start before the one of the section. Do not store the
    reason of an extension: it may be health data.
  - `material_access.py`: `MaterialAccess`, what the logged user may do now with a problem or page
    by its dates (#214), and by the archive date of the section, from which its students only read
    (#96, `SectionPeriod.is_archived()`, see "Archived sections" in `design/readme.adoc`): only the
    students of a section are stopped. Ask `access()`, never `CourseDates.access()`, whether they
    may solve it. `check()`, which `fetch_problem_version()` and `fetch_page()` call, aborts with
    403 (JSON, or `templates/not_open.html`) when the material is not open, or when an `Attempt` (a
    run, save, or answer, with the moment when it arrived) is out of those dates, which it logs
    (`run_rejected`, `save_rejected`, `answer_rejected`): never load a problem or page for a user
    without it (see "Opening and closing" in `design/readme.adoc`). `enter_course()` finds the course
    (`shown_version()`) and the section of the user for them, and stops with 409 an `Attempt` from
    the page of a section that the student left in another tab (`check_section()`,
    `X-Section-Code`).
  - `section_deadline.py`: `SectionDeadline` (`section_deadlines` table), the dates that the
    professor of a section sets by hand, by the names of the materials (#214): their deadlines, as
    the last minute when they are open, and when they open, and `check_deadline()`, the body of a
    change of any of both, checked (`DeadlineChange`).
  - `deadline_shift.py`: `changed_dates()`, the dates of a section, or of a student, after a change
    of the deadline of a material by hand (`change_deadline()`), of when it opens
    (`change_start()`), or of both, and `DeadlineShift`, the ones that follow it, which shift the
    same days (#235), refused with a `DeadlineError` (see "Shift of the deadlines" in `design/readme.adoc`;
    the count of the page, `shiftedCount()` of `static/js/course/deadline-editor.js`, follows the
    same rules: change both at once).
  - `deadline_controller.py`: `DeadlineController`, the changes of those deadlines in the Deadline
    column of the course page (`POST /section/<id>/deadline`, the `section_deadline` event), which
    answers the cells of the material, of the ones inside it, of the sections that contain it, and
    of the others that shifted (`templates/deadline_cells.html`), and the extensions of a student
    in their page (`POST /section/<id>/student/<user_id>/deadline`, the `student_deadline` event).
  - `contents_view.py`: `contents_view()`, the data of the table of the contents of a course
    (`templates/contents_macros.html`, `static/js/course/contents-table.js`), which the course page
    and the Exercises tab of the page of a student share: a change of the table changes both.
  - `course_contents.py`: `enabled_contents()`, the enabled contents of a course,
    `numbered_contents()`, the same ones with the numbers of the course page, and
    `list_materials()`, only its problems and pages, also without the drafts. Use them instead of
    walking the contents again.
  - `section_progress.py`: `section_progress()`, the progress of the students of a section that
    the Exercises, Concepts, and Others tabs of its page show: the units and graded materials of
    the version of the course of the section, numbered as the course page (`graded_contents()`),
    the topics and concepts of its concept map (`concept_contents()`), with the problems and pages
    that cover each concept (`concept_materials()`), or the components of tasks of the tree of its
    assessment scheme and their tasks, inside the components that nested schemes break down
    (`task_contents()`), and its students with their ids, avatars,
    and grades (`exercise_progress()`), the achievement of their concepts (`concept_progress()`),
    or the scores of their tasks (`task_progress()`), which `static/js/section/progress-table.js`
    shows in a table each, the grades of the exercises as links to their reviews, and the names
    of the students as links to their pages (see "Page of a section" in `design/readme.adoc`).
    `coordinator_progress()` gives the same tables to who coordinates the course, with only the
    names and grades of the students: never send more of them there (see "Grades for who coordinates
    a course" in `design/readme.adoc`).
  - `section_average.py`: `section_average()`, the average of the grades of the students of a
    section, with the ones of its components, for the header of its page, from the grades of every
    student loaded at once (`average_summary()` of `section_grade.py`).
  - `student_review.py`: `StudentReview` and `ReviewController`, the review of a student of a
    section by its professor, from the links of the grades of the table of its progress
    (`/section/<id>/student/<user_id>/problem/<name>` and `.../page/<name>`, with the subpaths of
    the problem page): the problem page with the solution of the student, its versions, and its
    test cases, which the professor edits and runs without saving anything (no commit, grade, nor
    answer; the run is limited and logged with `review_user_id`), and the page with the answers
    of the student, read only, with the answer keys behind a button.
    `ProblemController.get_problem()` and `PageController.get_page()` take the review (see
    "Review of a student" in `design/readme.adoc`).
  - `concept_assessment.py`: the assessment of the concepts of the students of a section by its
    professor (#228): `ConceptAssessment` (`concept_assessments` table: a row per assessment of a
    concept of a student, in the code of their section, with its date, the values of the
    criteria of the rubric of the concepts (`criterion_values`), and the notes for the student and
    for the professor), open while it changed less than the `lock_minutes` of the assessment scheme
    of the section ago, `ConceptRecord`, the assessments of a concept, whose achievement weighs the
    last value of each criterion, also of an earlier assessment, `concepts_grade()`, the grade of
    the concepts of a student weighed by their weight, and `check_fields()`, the fields of a change,
    checked.
  - `concept_prerequisites.py`: `prerequisites_to_review()`, the concepts that a student should
    review before one that they do not achieve (#227): the ones that it depends on
    (`ConceptMap.prerequisites()`) that fail too, by only the criteria with values
    (`ConceptRecord.recorded_achievement()`), or that have no values, and the ones behind the
    ones that fail, at most `MAX_SUGGESTED` (see "Assessment of concepts" in
    `design/readme.adoc`).
  - `requisite_assessments.py`: `RequisiteAssessments`, how a student did in the concepts that
    their course takes from the ones that it requires (#239), for the side panel of their page
    (`GET .../concept/<code>/requisites`, `templates/concept_requisites.html`, the
    `concept_lookup` event): only in the sections that the logged professor teaches (`sections()`),
    never by the name of a course alone, since others may teach it, and without notes (see
    "Assessment of concepts" in `design/readme.adoc`).
  - `student_concepts.py`: `StudentConcepts`, the concepts of the map of a course with the
    assessments of a student in a section, read only: the rows of their table in the tree of
    their topics, with the state of each concept and the prerequisites to review before it
    (`suggestion()`), and the total row (`table()`), which the
    Concepts tab of the course page shows (`templates/concept_macros.html`,
    `static/js/concept-table.js`), with only the notes for the student (`NOTES`), and the grade
    of the student in the section (`grade()`, with the grades of the components of tasks of
    `StudentTasks`).
  - `task_grade.py`: the grades of the tasks of the components of tasks of the assessment scheme
    of a section (#229): `TaskGrade` (`task_grades` table: a row per task of a component of a
    student, in the course and the code of their section, with its score, 0 to 100 or none, the
    values of the criteria of the rubric of its component, if any (`criterion_values`), or the
    value of its scale (`scale_value`), from which `component_fields()` computes the score, the
    notes for the student and for the professor, the professor who changed it last, kept as null
    after their user is deleted, and when),
    `best_tasks()`, the grade of a component, the average of the best tasks that count of a
    student, a task without score counting 0, and the ones that do not count, and
    `check_task_fields()`, the fields of a change, checked.
  - `grade_history.py`: `GradeHistory` (`grade_history` table), the grade of each student in each
    problem, page, and task at the end of each day, for the charts of their progress, and
    `rebuild()`, which makes it again from the log (`make activity`). Log the grades of problems and
    pages in their event (`GRADE_EVENTS`). See "Grades over time" in `design/readme.adoc`.
  - `course_grade.py`: `CourseGrade` (`course_grades` table), the grade of each student in each
    section, the final one once it ends, with a copy of the data of the section, which survives it.
    Store the grades of problems and pages with `store_grade()`, which also keeps their history,
    never with `Progress.store()` alone, and call `store_grades()` after the commit of any other
    change of the grades of a section: its assessments, tasks, scheme, version, or repo. Read this
    table, instead of loading the courses, to show the grades of many courses at once. `rebuild()`
    calculates all of them (`make grades`). See "Final grades" in `design/readme.adoc`.
  - `student_tasks.py`: `StudentTasks`, the components of tasks of the tree of the scheme of a
    section with the grades of a student, read only: the rows of their tables (`table()`), the
    components of a nested scheme inside the component that it breaks down, with the state of
    each component (its grade and the tasks that do not count; the grade of a component of a
    scheme weighs the ones of its breakdown, `component_grade()`), and the rubric of a component
    with its criteria, scales, and descriptors, with the values and levels of the criteria of each
    task (`rubric_view()`, `criteria_view()`), or its scale, with the value and level of each task
    (`scale_view()`, `value_view()`), which the Others tab of the course page shows
    (`templates/task_macros.html`), and their grades for the grade of the student in the section
    (`component_grades()`).
  - `section_student.py`: `EditableConcepts` (`StudentConcepts` with the notes for the professor
    and the state of the lock, whose answers carry the prerequisites to review of every concept,
    `templates/concept_suggestions.html`), `EditableTasks` (`StudentTasks` that the professor
    changes: `POST .../task/<component_id>/<number>`, the `task_grade` event, without the text of
    the notes, in the Others tab of the page, `templates/task_macros.html`,
    `static/js/section/task-grades.js`, answered with the states of the component and of the
    components of schemes above it) and `SectionStudentController`, the page of a student
    of a section for its professor (`/section/<id>/student/<user_id>`,
    `templates/section_student.html`, `static/js/section/student-concepts.js`), checked by
    `StudentReview.find()` (a request that stores a grade that a change of the scheme could delete
    calls `CourseSection.lock(shared=True)` first): the grade of the student in the section, the
    contents of the course as the student sees them, whose links open their reviews, and whose
    deadlines the professor extends for the student (Exercises tab, `contents_view()`,
    `StudentReview.dates()`), and the concepts of the map in the tree of their topics, with their
    definitions and the assessments of the student, which save themselves (`POST
    .../concept/<code>`, and `.../concept/<code>/new` for a new one, 409 after the last one closed),
    and the `concept_assess` event, without the text of the notes
    (see "Assessment of concepts" in `design/readme.adoc`), and how to assess them for the side
    panel (`GET /section/<id>/scale`, `templates/assessment_scale.html`, only for the professor of
    the section), from the buttons of the headers of the criteria.
  - `section_grade.py`: `section_grade()`, the grade of a student in a section: the grades of its
    components (the progress in the exercises, the grade of the concepts, and the components of
    tasks, the average of their best tasks that count, `best_tasks()`) weighed by the weights of the assessment scheme of the
    section (`COMPONENT_WEIGHTS`, 40 and 60, by default, or `EXERCISE_WEIGHTS` in a course without
    concepts, `default_weights()`), only the components that the course has
    (`component_weights()`), `grade_summary()`, the grade for the pages, with the names of the
    components of tasks, and `average_summary()`, the average of the ones of several students,
    without the ones who attempted nothing.
  - `concept_map.py`: `load_concept_map()`, the concept map of a course (`concept_map` of its entry
    in the catalog, #228): a `ConceptMap`, which `MapReader` reads, with its tree of `Topic`, its
    `Concept` by code, and its relations (`is_a`, `depends_on`), bounded and checked (cycles too),
    its texts in the locales of the course (`in_locales()`), shown in the language of the user or
    else in its main locale (`text()`), whose warnings `parse_courses()` keeps in the course, in
    the `concept_map` of the `vyg.Course`; `ConceptMap.link()`, which completes it with the maps
    of the courses that it requires (#227, `outlines/linked_map.py`): `concepts` has only the ones
    that the course assesses, the ones that it defines and the ones that its topics reassess, and
    `known` also the other ones of those courses, which its materials may cite; `ConceptMap.prerequisites()`, the
    concepts that one depends on, also through the ones more general than it; `assessed_in`, the
    required courses that assess each concept that it takes from them; and the concepts of
    problems and pages,
    the ones of their entry joined with the ones of their file (`join_concepts()`, warned when they are not known, with the most similar
    one, `similar()`) (see "Concept maps" in `design/readme.adoc`). A change of its fields
    changes `tools/schemas/concepts.schema.json` too (`tests/test_schemas.py`).
  - `material_concepts.py`: the concepts of the problems and pages as the pages show them (#207):
    `concept_view()`, their name and synonyms in the language of the user, and the search of the
    contents of the course by them (`concept_query()`, `?q=concept:<code>`); `contents_concepts()`,
    the Concepts column of the course page, and `material_concepts()`, the ones of the information
    panel of a problem, both shown by `cited_concepts` of `macros.html`, with the ones that the map
    lacks marked only for the professor who owns the course.
  - `course_config.py`: `CourseConfig(ConfigFile)`, the file of the root of a repo with its
    courses, which may include the file of each course (`{"include": "courses/progra1.yaml"}`,
    paths relative to the root, one level, `MAX_INCLUDES` files and `MAX_SIZE` bytes in all); the
    includes that cannot be used leave out their courses, and their errors go to the pull job
    (`include_errors`). `ConfigIncludes` of `src/config_includes.py` reads the included files, also
    the ones of a curriculum. A course may include the file of its concept map, in the same limits
    (`include_concept_maps()`), and one that cannot be used leaves the course without its map,
    with a warning.
  - `material_points.py`: the points and weights of the problems and pages of each version of a
    course (`course_values()`, kept while the cache of courses keeps the version): the weight of the
    catalog or of the configuration file of the problem, or else its points (`material_value()`),
    none for drafts (`drafts_of()`), the concepts that each one cites (`concepts_of()`), whether a
    page plays a video or audio, for its icon in the contents (`media_of()`, `page_media()`),
    `weighted_progress()`, the progress weighed by the weights, as `contents-table.js` computes it,
    and `grade_level()`, the level of a grade (`GRADE_LEVELS`, the same as `static/js/progress.js`,
    or `UNATTEMPTED` when `some_attempted()` is false: a gray 0, not a failure), whose color the
    pages show it in (see "Grades and progress" in `design/readme.adoc`). Problems are counted
    without loading them, pages are loaded (`PageLoader.load()`).
- `src/problems/`: package with the programming problems (imported as
  `problems.problem_loader`...).
  - `problem_controller.py`: `ProblemController`, the problem page: statement, runs of solutions
    in a backend, saves of solutions to the student repo without running them (`save_work()`, the
    Save button, with no row in `runs`), and the files of problem folders, also for the review of a student
    (`courses/student_review.py`), whose runs save nothing. A run or save goes to the versions of
    the problem that it solves (`solved_versions()`), the one of the section that the user sees and
    maybe the one of their other section, none in a review, and its grade only to the ones of
    `graded_versions()`. Every route loads its problem with
    `load_problem()`, which answers 404 for a draft to who does not see it (`hides_drafts()` of
    `courses/course_viewer.py`, see "Drafts" in `design/readme.adoc`): never load a problem for a
    user without it.
  - `submission.py`: what judges a run: the fields of the problem and of the solution that the
    backend gets (`backend_problem()`, `backend_solution()`), and the ones that the frontend grades
    (`graded_problem()`), and `shared_languages()`, the languages that two versions of a problem
    judge the same. A new field that changes a grade goes in one of them.
  - `problem_version.py`: the version of a problem that judged a run, for the activity log
    (`problem_version()`): its folder in its professor repo (`problem_folder`), the commit of the
    course (`course_commit`), and the last commit that changed the problem (`problem_commit`, git
    memoized per worker), and `problem_location()`, which checks a `problem_folder` of the log
    before it becomes a path, and that its clone is a bare repo.
  - `problem_loader.py`: fills a `vyg.Problem` from its folder in the commit of its course
    (`MaterialFolder` of `src/content/`): configuration file, statement converted from HTML,
    Asciidoc, or Markdown (`content/document.py`), the files of the initial code of each language,
    the main file first, and test cases. `ProblemLoader.load()` returns a loaded copy of a problem
    of a course from `MaterialCache`; copies are never changed after their load.
    `ProblemLoader.summary()` finds the points and weight of a problem, whether it is a
    draft, and its concepts, without loading it: only its configuration file and the names of its
    test files (`choose_test_files()`, shared with the load), from the files of the version of the
    course shared by its problems (`points_tree()`, three git processes for the whole course).
    `is_kept_from_students()` tells whether the students see a loaded problem: ask it instead of
    `vyg.Problem.is_draft()`, since a problem without languages in common with its course
    (`has_language_conflict()`) is kept from them as a draft.
    `choose_solution_tests()` sets the effective test cases that students must and may write
    (`min_solution_tests`, `max_solution_tests`) and their points, which `grade()` and
    `solution_test_credit()` of `problem_controller.py` count (mirrored by `requiredTests()` of
    `problem.js`).
  - `problem_config.py`: `ProblemConfig(ConfigFile)`, the file of a problem folder: checked fields
    of `vyg.Problem`, also its information (`INFO_FIELDS` and `INFO_TEST_FIELDS`: authors,
    concepts, dates, times, and the difficulty and description of test cases, which the backend
    never gets), settings of the test cases of files, and languages, which restrict the ones of
    the problem, every language of VygOJ by default, combined with the ones of the course by
    `ProblemLoader.choose_languages()` (#210, see "Languages of a problem" in
    `design/readme.adoc`), and `check_defaults()`, the same checks of
    the fields that courses and sections set for their problems (`vyg.INHERITED_FIELDS`, which
    `vyg.Problem` takes under its own, and `tests.default`, which `ProblemConfig` puts under the
    one of its file). The problem page shows the warnings (`Material.get_warnings()`, also the
    ones of its course and sections, `add_catalog_warnings()`) only to the professor who owns the
    repo, also about the fields that VygOJ does not have, but for the metadata and the pending
    ones (`IGNORED_FIELDS`). `exposed` and `courses` (`USAGE_FIELDS`), the evaluations where the
    problem was given and the courses that it suits, only warn that professor
    (`ProblemLoader.check_usage()`, #211): keep them out of `vyg.Problem`, which reaches the
    students. A change of its fields changes `tools/schemas/problem.schema.json` too
    (`tests/test_schemas.py`).
  - `problem_info.py`: `ProblemInfoController`, the information of a problem for the side panel
    (`GET /problem/<course>/<problem>/info`, an HTML fragment of `templates/problem_info.html`
    with its facts and a table of its test cases), with its values checked again, and the
    `info` event of the activity log.
  - `integer_ranges.py`: `IntegerRanges`, sets of integers written as `"2,4,10:15,20:"`, the
    keys of `tests` in the configuration file of a problem (and the editable lines of #201).
- `src/content/`: package with what problems and pages share (imported as `content.document`...).
  - `material_folder.py`: `MaterialFolder`, the files of the folder of a material in the commit
    of its course, read through `GitTree`, with the warnings `too_big`, `symbolic_link`, and
    `not_utf8`; `material_path()`, the folder of a material in its repo; and `course_tree()`.
  - `document.py`: `convert_file()`, the HTML of a file in AsciiDoc (`convert_asciidoc()`:
    `asciidoctor` in a temporary folder with the files of its folder, `write_folder()`, with the
    extension `mermaid_block.rb`, which keeps the `[mermaid]` blocks for the browser, and the ones
    of the caller, e.g. `questions_block.rb` of pages; its time, memory (`ulimit -v` in `sh`,
    only in Linux), and HTML bounded, and `ConversionError` tells why it did not convert a file:
    the reasons that it rejects, which would repeat, and their warnings for the professor, or a
    failure that may not repeat), Markdown, or HTML; `convert_asciidoc_files()`, several files in
    one process of `asciidoctor`, with the time of one file for each process; `converter_hash()`,
    the hash of its options, limits, and extensions; `take_title()`, `heading_levels()`, and
    `renumber_headings()`; and `CONTENT_SCRIPTS`, the scripts of the pages that show it.
  - `rich_text.py`: `rich_html()`, the sanitized HTML of the short texts in Markdown of the official
    documents of the courses (`src/outlines/`), only with the format of a document. The texts of
    statements and pages are of `document.py` and `sanitize.py`.
  - `material_cache.py`: `MaterialCache`, the loaded problems and pages of each worker, which drops
    the least recently used ones beyond `MAX_LOADED_MATERIALS_SIZE` bytes.
  - `material_warnings.py`: the texts of the warnings of problems and pages for their professor,
    and `add_catalog_warnings()`, the ones of the entries of their course and sections.
  - `media_urls.py`: the media servers of `MEDIA_HOSTS`, whose images, videos, and audio the
    statements and pages may show: the check of the setting, their sources for the CSP, and
    `MediaUrls`, which checks each URL for the sanitizer, finds the relative ones in the folder of
    the content or else in the `media_url` of the catalog (`Material.get_media_url()`), and makes
    the warning of the professor.
  - `repo_files.py`: `send_repo_file()`, the images, videos, audio, and subtitles of a folder of a
    course repo (`FILE_TYPES`), for statements, pages, and the cards of courses.
- `src/pages/`: package with the pages of courses, e.g. lessons (`vyg.Page`, an entry
  `{type: page, file: ...}` of the catalog, named after its file), and their banks of questions
  (`vyg.QuestionBank` of `vyg.Question`), which students answer (see "Questions of pages" in
  `design/readme.adoc`).
  - `page_loader.py`: `PageLoader`, the file of a page converted to HTML and sanitized, in parts
    around its banks of questions, from `MaterialCache`, and `file_path()`, its file in the repo,
    which never leaves it. A page in AsciiDoc comes from `PageCache`, or else it is converted and
    kept there.
  - `page_cache.py`: `PageCache`, the pages in AsciiDoc of each professor repo converted by
    `asciidoctor`, not sanitized, in `DATA_FOLDER/user/<username>/cache/<repo>/`, named after the
    hash of their conversion (`page_conversion_hash()`: the tree of the folder of the page in
    git, its file, the limits, and `converter_hash()`), and the pages that it rejected, and
    why.
  - `page_conversion.py`: `prepare_pages()`, which the pull job runs: the pages of the new commit
    that the cache does not have, converted in one process of `asciidoctor` (in batches of
    folders bounded by `MAX_PROBLEM_SIZE`), and the cleanup of the conversions that neither the
    commit nor the sections use (see "Converted pages" in `design/readme.adoc`).
  - `questions_block.rb`: the Asciidoctor extension that takes the banks of questions
    (`[questions]` sidebars) out of a page, leaves a mark of a random token in their place, and
    writes them in JSON before its HTML, with their answer keys and the `:concepts:` attribute of
    the page. Its inline macro `number:[...]`
    and `text:[...]` collects the fields of each part of a question, and leaves a mark of the
    token in their place too. A list with the `items` style after a single choice is a matrix,
    which takes that choice as its categories, and a checklist a multiple selection.
  - `question_reader.py`: `QuestionReader`, the banks of a page read from that JSON, with their
    HTML sanitized, split at the marks of their fields, and the answer keys in private attributes
    of `vyg.Question`, which never reach the browser, their matrices and surveys checked, and
    the warnings of their mistakes for the professor; `split_output()` and `place_banks()`, the
    HTML of the page split at the marks.
  - `fields.py`: the answer keys of the fields of questions, which score the values of students
    from 0 to 1 and tell the right answer: `NumberField` (ranges of `Decimal`, e.g. `4:5,8`) and
    `TextField` (texts, their `similarity` with `difflib`, and `case_sensitive`), with `key()`,
    the whole key for the review of a professor, bounded by `MAX_FIELD_VALUES` and
    `MAX_TEXT_LENGTH`; the normal form of the values of students
    (`student_number()`, `normal_text()`); and `asciidoc_text()`, a text of the professor read
    back from the substitutions of asciidoctor.
  - `questions.py`: `PageQuestions`, the questions of a page drawn for a student (seeded by the
    user, course, page, and bank, the answered ones first), the order of their options and of
    the items of their matrices (`%shuffle`), the values of students read and graded, the grade
    of the page, and the views of the questions for `templates/question.html`, without answer
    keys while they are open, and without marks on the items of matrices, or read only with the
    keys of every question in the review of a student by their professor (`review`).
  - `answer.py`: `Answer` (`answers` table: a row per item and attempt of a student, with the
    code of their section, and the items and pages answered in sections) and `QuestionState`, the
    attempts, scores, grade, and right and failed values of a question for a student (a value
    with a score more than 0 is right, e.g. a text 90% similar to a right one, and the right
    items are the ones of the last attempt).
  - `survey_results.py`: the results of the surveys of a page in the sections of a professor
    (`templates/survey_results.html`): the totals of each option and category, and the answers of
    each student, or only the totals of an anonymous survey, from `ANONYMOUS_MIN_ANSWERS`.
  - `page_changes.py`: the changes of the questions of a page between the version that
    sections show and the last pull that affect the answers of their students: the warnings of
    the page for its professor (`version_changes()`) and the confirmation of the update of a
    section (`section_changes()`).
  - `shared_questions.py`: `shared_question()`, the question of the page of the other section of a
    student that takes their answers too: with the same items, options, and answer keys, never
    from an anonymous survey to one that is not; and `same_questions()`, whether the version of a
    section that the professor chose has the questions of the last one, so it takes their answers.
  - `page_controller.py`: `PageController`, the page of a page (`templates/page.html`), the files
    of its folder (`/page/<course>/<page>/files/`), and the answers to its questions
    (`POST /page/<course>/<page>/answer`), which store a new attempt and the grade of the page in
    `Progress` (if it has points), log an `answer` event (without the values of an anonymous
    survey), and answer the question in its new state as HTML in JSON for `question-form.js`, or
    with a redirect without scripts. An answer also goes to the other section of the student, if
    it takes it (`share_answer()`). Its professor also sees the results of its surveys and the
    changes of its questions from the versions of the sections. `show()` also draws the page of a
    student for the review of their professor.
  - `page_info.py`: `PageInfoController`, the information of a page for the side panel
    (`GET /page/<course>/<page>/info`, an HTML fragment of `templates/page_info.html`): its
    concepts, its points, and how many questions each student gets, never their texts nor keys,
    with the `info` event of the activity log.
- `src/forms.py`: helpers of the forms (WTForms): `CampusCodeField` is the code of a campus, of a
  section or a unit, and `choices()` makes the options of choice fields
  as `SelectChoice` from pairs of value and label; WTForms 3.4 removes the options as tuples.
  `strip()`, `none_if_empty()`, `clean_line()`, and `clean_text()` are filters of their fields, and
  `check_website()` the validator of the addresses of websites (`is_website()`, only https).
- `src/sanitize.py`: `sanitize_html()` cleans HTML of course authors (statements and pages) with
  `nh3` (allow lists of tags, attributes, CSS properties, and URL schemes; only images, videos, and
  audio of the content folder and of `MEDIA_HOSTS`). It rewrites relative URLs to the files route of
  the content, with the commit of its version (`?commit=<commit>`).
- `src/limits.py`: limits of the runs (time, output size). `config.py` sets an absolute range and
  a default per limit (per language if a dictionary), professors choose values in the problem,
  and `Limits` computes the effective values sent to the backend and the timeouts that follow. It
  also checks the sizes of problems, solutions, and results (`SIZE_SETTINGS`, in bytes of UTF-8),
  whose defaults are the ones of the backends; see "Sizes" in `design/readme.adoc`.
- `src/reports.py`: the reports of the administrators (`/admin/reports`, `ReportController`, and
  the badge of the site settings of the header, with their count, colored by the worst one).
  `StartCheck` runs before the servers start (`manage.py check-backends`, run by `make`): it
  reports a frontend that did not stop in order after its last start (`abnormal_stop`, with the
  last event of the activity log), asks the backends for their status, compares their limits
  with the settings of `config.py` (`BACKEND_LIMITS`: a backend that accepts less is an error,
  more a warning), and keeps the check in `DATA_FOLDER/reports/start.json` until the next start;
  the page adds the disk (`DiskReport`). See "Limits of the backends" and "Stops of the frontend"
  in `design/readme.adoc`.
- `src/sso_provider.py`: `SsoProvider` (`sso_providers` table, each one of an institution,
  configured by administrators in `/admin/users`; client secrets are in `SSO_CLIENT_SECRETS` of
  `config.py`, never in the database), and `UserIdentity` (`user_identities`: issuer and subject of
  the ID tokens of each user, and the last email that a provider proved, `prove()`, with its
  institution, which never tells that they study or work there).
- `src/sso.py`: single sign-on with those OpenID Connect providers (Authlib). A provider only proves
  the emails of the domains of its institution (`verified_email()`): keep it so. `SsoController`
  (login and callback, which
  finds, links, or creates the user, also the ones invited to a section if the provider does not
  create users, and accepts their invitations), and `SsoAdminController` (provider forms).
- `src/table_file.py`: `read_table_file()`, the text of a CSV or TSV file that a user sends,
  bounded, shared by the import of users (`admin.py`), the lists of students, and the imports of
  academic units and of the courses of study plans, which the user reviews before confirming them.
  These two also share `sent_text()`, the text of the file, or the one that the review sends again,
  and `read_rows()`, its rows by the names of its columns; use both, with the `review_form` and
  `confirm_form` macros, for another import of this kind. Show the field of such a file and what
  happened with each row with the `table_file` and `table_report` macros of `macros.html`.
- `src/admin.py`: `UserAdminController`, the users page of administrators (`/admin/users`): the
  disk that each user takes (`DISK_SIZE`, the stored sizes of their student repo and professor
  repos, sortable, and `DiskUsage`, its percent and color step from the limit of their role), edit
  the student ID, full name, email, roles, and status of users, remove their photo
  (`avatars.py`), hide their résumé (`src/resumes/`), and suspend, activate, or delete them (never the logged administrator, who
  cannot remove their own administrator role nor change their status either), and import users
  from a CSV or TSV file (`import_users()`). The staff role is never set there: it comes from
  the academic units that the user heads (`src/units/`). Suspended
  users (`status` column of `users`) cannot log in, and
  `refresh_session()` in `users.py` logs out suspended and deleted users at their next request.
  Tables with data of users declare their foreign key with `ondelete='CASCADE'`, so deleting a
  user deletes it, and the folder of the user in `DATA_FOLDER` is deleted after the commit, with
  the clones of their professor repos; the key of the user who changed a row of another user
  declares `ondelete='SET NULL'`, so the row stays (`grader_id` of `task_grades`), and so do the
  head of an academic unit (`head_id` of `academic_units`), the coordinator of a teaching team
  (`coordinator_id` of `teaching_teams`), the author of the letter to the students of a section
  (`author_id` of `section_syllabi`), and the section of an assistant (`section_id` of
  `section_assistants`).
- `src/units/`: package with the academic units (imported as `units.academic_unit`...), see
  "Academic units" in `design/readme.adoc`.
  - `academic_unit.py`: `AcademicUnit` (`academic_units` table: name, the type of an institution,
    `institution_type`, one of `INSTITUTION_TYPES`, none in the other units, acronym, its code in the
    institution, unique in it, `code_units()`, the unit that contains it, `parent_id`, none for an
    institution, the user who heads it, `head_id`, the prefixes of the codes of its courses,
    `course_prefixes`, each one of a single unit of the institution, `prefix_units()`, its campus,
    or else the one of the nearest unit that contains it, `own_campus()`, its website, and its
    logo), the trees of the institutions in order (`unit_trees()`), at most `MAX_LEVELS` levels and
    `MAX_UNITS` units each, `lock_units()`, which every request that changes the units or the
    staff role calls first, and `update_staff()`, which gives the staff role to the
    users who head a unit and takes it from the others: never set that role anywhere else.
    `InstitutionDomain` (`institution_domains` table) is an email domain of an institution
    (`email_domains()`), of a single one.
  - `institution_domain.py`: `DomainsField`, the field of those domains in the form of an
    institution, which only administrators change, and `email_domain()`.
  - `unit_access.py`: `UnitAccess`, what the logged user may do with each unit (#236): an
    administrator manages all of them, and who heads a unit the ones inside it, at any level, but
    not their own. Who heads an institution only `configures()` it: its form has the fields that
    identify it, and its head, read only (`UnitForm.fix_identity()`). Every request of the pages
    of the units takes it, by `head_id` and never by the staff role (the public page of a unit with
    `is_public`, which does not stop the others), and the ones that change the units with
    `UnitAccess.for_change()`, which locks them (see "Units managed by their heads" in
    `design/readme.adoc`).
  - `unit_logo.py`: the logo of a unit, the address of an image in a server of `MEDIA_HOSTS`
    (`logo_url`) or a picture sent with its form (`logo_guid`, in `DATA_FOLDER/unit/<id>/`):
    `logo_src()` gives the URL of any of them, checked again, and `logo_unit()` the unit whose logo
    represents another one, both globals of the templates: show them with the macros of
    `templates/unit_macros.html` (see "Logos of the units" in `design/readme.adoc`).
  - `unit_form.py`: `UnitForm`, the form of a unit, with the checks of its fields, and
    `InstitutionForm`, the fields that it shares with the request of an institution.
  - `head_search.py`: `find_head()`, the active user of a username or email, and `HeadController`,
    the users that the head field of that form, and the one of a professor, find while the user writes
    (`static/js/admin/head-search.js`, see "Search of the heads" in `design/readme.adoc`). Who is
    not an administrator finds only professors and staff of their institution by their names
    (`is_near()`, also for the professors of `professor_search.py`), and the others by their whole
    email: keep it so.
  - `unit_sections.py`: `UnitSectionController`, the sections that a unit offers
    (`/admin/units/<id>/sections`, `templates/unit_sections.html`), for administrators and heads, who
    delete or archive them (`courses/section_removal.py`): never show them who the students are.
  - `unit_search.py`: `search_units()`, the units of an institution that the form of a course of a
    study plan finds while the user writes, and `find_units()`, the ones of every institution, for
    the search of the header.
  - `unit_controller.py`: `UnitController`, the public list of institutions (`/institutions`,
    `templates/institutions.html`) and the tree of the units of one (`/institutions/<id>`,
    `templates/institution.html`), with the heads, sections, and actions only for who manages some
    unit of it, and its calendar only for administrators: never send them to the others. Also the
    form of a unit (`templates/academic_unit.html`), logged as `academic_unit`.
  - `unit_page.py`: `UnitPageController`, the public page of a unit (`/unit/<id>`, #248), with its
    degrees, its offers, its professors, and, only for who changes it, its form. `unit_viewer.py`:
    `UnitViewer`, what the user or visitor who opens it sees (`can_edit`, `can_configure`,
    `sees_plan()`, `sees_offer()`). Visitors open this page: never send them, not even hidden or in an attribute,
    what only who manages the unit sees, e.g. the hours and status of the professors, and add a
    new private datum to `PRIVATE_PARTS` of `tests/test_unit_page.py` (see "Public page of a unit" in
    `design/readme.adoc`).
  - `unit_routes.py`: the routes of the pages and changes of the units, their professors, their
    degrees, and their offers, which `main.py` adds to the application (`add_unit_routes()`). Put the new ones there.
  - `unit_change.py`: what the changes of the professors, degrees, plans, and their courses share:
    `find_for_change()`, which locks the units and stops who does not manage the item, the
    answers with errors (`refuse()`, `refuse_form()`), and the question that the user must accept
    first (`ask()`, status 409). Every request that changes them starts with `find_for_change()`.
  - `unit_professor.py`: `UnitProfessor` (`unit_professors` table), the professors of each unit
    (#248), with their appointment, hours, status, and base unit, exactly one in each institution.
    `ProfessorRow` tells the status that the pages show: who is active but teaches no section is
    inactive, which is computed each time: never store it. The status may be health data: never log
    it, nor show it to others. `own_units()` gives the units where a user works to
    the menu of units of the header (`src/menus/unit_menu.py`).
    `professor_form.py`: `ProfessorForm`. `professor_controller.py`:
    `ProfessorController`, their changes, logged as `unit_professor`, which answer the tables again
    (`templates/professor_macros.html`), and the search of the users to add, who get the role of
    professor (see "Professors of the units" in `design/readme.adoc`).
  - `unit_file.py`: `read_units()`, the units of the file that an administrator imports, an outline
    by indentation or a table with the parent of each unit, as `UnitEntry`; `unit_import.py`:
    `UnitImport`, those units compared with the ones of the database, which an import never
    changes, with their errors; `import_controller.py`: `ImportController`, which shows them first
    (`templates/unit_import.html`) and stores them when the administrator confirms (see "Import of
    units" in `design/readme.adoc`).
  - `institution_stats.py`: `institution_stats()`, how many units, professors, degrees, courses,
    sections, and students each institution has, which everybody sees (#257), all counted by the
    database. Nothing tells the institutions of a person from the others: keep it so (see
    "Statistics of the institutions" in `design/readme.adoc`).
  - `institution_request.py`: `InstitutionRequest` (`institution_requests` table), the institution
    that a professor asks for (#257), one at a time, until an administrator accepts it. It is not a
    unit before: never add it to `academic_units` nor show it to others. `request_form.py`: its
    forms; `request_controller.py`: `RequestController`, which stores, accepts, and rejects it,
    logged as `institution_request` (see "Requests of institutions" in `design/readme.adoc`).
  - `institution_calendar.py`: `InstitutionCalendar`, the days without lessons of an institution,
    which its units share: Holy Week (`skips_holy_week` of `academic_units`) and its breaks,
    `LessonBreak` (`lesson_breaks` table: name, first and last days, and whether it repeats every
    year), see "Calendar of an institution" in `design/readme.adoc`.
  - `calendar_form.py`: `CalendarForm`, the form of that calendar, with a row per break.
  - `calendar_controller.py`: `CalendarController.save()` (`POST /admin/institutions/<id>/calendar`),
    which asks first (`templates/calendar_update.html`) when the calendar changes dates of the
    sections (`calendar_changes()` of `src/courses/calendar_changes.py`).
- `src/menus/`: package with the menus of courses, units, and deadlines of the header, and its
  search (#250, imported as `menus.star`...), see "Menus of courses and units", "Menu of
  deadlines", and "Search of the site" in `design/readme.adoc`.
  - `menu_controller.py`: `MenuController`, the lists that the menus ask for when they open, HTML
    fragments, and the changes of the stars. Never make a query for a menu in every page.
  - `course_menu.py`: `CourseMenu`, the courses that the user may enter now, by what they do in each
    one. Visits and stars only order them: never show a course because of them. `unit_menu.py`:
    `UnitMenu`, the units of the user, the most visited ones, or the institutions.
  - `deadline_menu.py`: `DeadlineMenu`, the exercises that a student has not passed and that close
    soon, with their dates of `dates_for()`, and how many are near, for the badge. `header_user()`,
    a global of the templates, is the only query that the header makes for the menus in every page:
    the id of the user and whether they are a student. The ones of the administrators also count the
    reports and the requests of institutions.
  - `site_search.py`: `SiteSearch`, the courses, problems, pages, and units that the text of the
    search finds, only what the user may open now: a new kind of result must ask the same rules as
    its page. Visitors find only what is public.
  - `star.py`: `Star` (`stars` table), the courses and units that a user keeps at the start.
  - `unit_visit.py`: `UnitVisit` (`unit_visits` table), how much each user visits each unit lately,
    counted by the routes of their pages (`count()`). The visits to courses are in
    `daily_activity`, and both weigh as `visit_weight()` of `daily_activity.py` tells.
- `src/degrees/`: package with the degrees (careers) of the academic units (imported as
  `degrees.degree`...), see "Degrees" in `design/readme.adoc`. Never call them programs, which are
  the code that the judge runs.
  - `degree.py`: `Degree` (`degrees` table: the unit that offers it, its institution, code, level,
    a key of `DEGREE_LEVELS`, and title) and `StudyPlan` (`study_plans` table: code, title, and the
    year and term when it starts). `plan_rows()` tells the state of each plan
    (`PLAN_STATES`) by those starts: never store which one is in force.
  - `unit_degree.py`: `unit_degree()`, the three degrees that every unit has without adding them
    (`UNIT_LEVELS`): the one of its service courses (`service`, #252), the ones that it teaches for
    the careers of other units, the one of its complementary courses (`complementary`, #260), the
    ones of any student of the institution, and the one of its free courses (`free`, #253), the ones
    of people who are in no degree. Each one is stored with its first plan and deleted with the last one, so
    it may have no id, and until then only who manages the unit sees it. Their plans have levels
    instead of terms, and neither slots nor emphases: ask `is_career` for that, and
    `is_extracurricular` for what is only of the complementary and free courses, as their offers. The
    sections of the service courses are
    as the ones of the careers, which share them. The page of the unit shows their titles without
    the name of the unit (`short_title()`). The texts in English say _open courses_, never _free_,
    which would tell that they have no cost (see "Service courses", "Complementary
    courses", and "Free courses" in `design/readme.adoc`).
  - `degree_form.py`: `DegreeForm`, `UnitDegreeForm`, without level, and `PlanForm`, with the checks
    of their fields. The page of a unit has all its forms at once, so each field has an id of its
    own (`plan_code`).
  - `degree_controller.py`: `DegreeController`, the changes of the degrees and their plans, also
    the copy of a plan with its courses (`copy_courses()` of `plan_course.py`: a new column of
    `PlanCourse` goes to its `COPIED_COLUMNS` too), for
    who may add units to the unit (`UnitAccess.may_add()`), logged as `degree` and
    `study_plan`. A change answers the table again (`templates/degrees.html`), or the
    errors of the fields as JSON with status 400 (`units/unit_change.py`).
  - `plan_course.py`: the courses of the plans, their curriculum (see "Curriculum of a study plan"
    in `design/readme.adoc`): `InstitutionCourse` (`institution_courses` table: the code and name
    of a course, and the unit that teaches it, shared by the plans of its institution, not the ones
    of the judge, `RepoCourse`), and `PlanCourse` (`plan_courses`: the credits, term, position,
    requisites, and emphases of a course in a plan, or a slot, whose code ends with a hyphen, e.g.
    `OPT-`, with its own unit; an elective has no term). `PlanCourse.unit` is the unit of the plan,
    and `teaching_unit` the one that teaches the course. Name the terms with `term_name()`, which
    are levels in a plan of service, complementary, or free courses. After a change that takes a course from a plan
    call `delete_unused_courses()`.
  - `plan_emphasis.py`: `PlanEmphasis` (`plan_emphases` table), an emphasis of a plan, and its form.
    A course without emphases is common to all of them, so delete the ones that are only in an
    emphasis (`own_courses()`) with it. `emphasis_controller.py`: `EmphasisController`, their
    changes, logged as `plan_emphasis` (see "Emphases and electives" in `design/readme.adoc`).
    `coordinated.py`: `Coordinated`, who coordinates an emphasis, or the common courses of a plan
    (#262), which gives no permissions; `plan_coordinator.py`: `PlanCoordinatorController`, which
    names them, with the form of `plan_coordinator_form.py`.
  - `requisites.py`: the requisites and corequisites of a course of a plan, texts with the codes of
    the courses (`parse_requisites()`, `write_requisites()`): the database has signs for the words
    between them, so show them with `shown_requisites()`. `course_links.py`: `LinkFinder`, the
    courses of a curriculum that they join, for its arrows, and the ones to review, which are only
    warnings (see "Requisites" in `design/readme.adoc`).
  - `plan_course_form.py`: `PlanCourseForm`, with the checks of its fields: only who manages the unit
    that teaches a course changes its name and unit, a course is once in each emphasis, and a plan
    takes a course of another unit only if it is a service one.
  - `service_courses.py`: that rule (`service_units()`, `may_have()`, #252), and `career_courses()`,
    the careers that have the courses of a plan of service courses, only in the plans that are, or
    will be, in force, since visitors see them (see "Service courses" in `design/readme.adoc`).
  - `plan_reader.py`: `PlanReader`, what the files that fill a plan share: the units, courses, and
    emphases that they name, and the check of each course with `PlanCourseForm` (`check_form()`).
  - `plan_import.py`: `PlanImport(PlanReader)`, the courses of a CSV or TSV file as a plan without courses would
    have them, each row checked with `PlanCourseForm`, so a new rule of the form is one of the file
    too, and a new field of a course needs its column; `plan_import_controller.py`:
    `PlanImportController`, which shows them first (`templates/plan_import.html`) and stores them
    when the user confirms (see "Import of a curriculum" in `design/readme.adoc`).
  - `curriculum.py`: `Curriculum`, the courses of a plan in an emphasis, or the common ones, by
    terms, and the electives, as the page of the unit shows them (`view()`,
    `?plan=<id>&emphasis=<id>`, `templates/curriculum_macros.html`), and the answer of the changes
    (`answer()`, `templates/curriculum.html`). `Curriculum.chosen()` takes the emphasis of the URL
    (`chosen_emphasis()`): call one of them before a change, since they stop the request if the
    plan does not have it. The offers show it too, with the sections of each course.
  - `curriculum_controller.py`: `CurriculumController`, the changes of the courses of a plan,
    logged as `plan_course`, which answer its curriculum, and the searches of the courses of the
    institution and of the units that teach them.
- `src/outlines/`: package with the official programs of the courses (#262, imported as
  `outlines.course_outline`...), see "Course outlines" in `design/readme.adoc`. Call them outlines
  in the code, and _programa del curso_ in Spanish, never programs.
  - `course_outline.py`: `CourseOutline` (`course_outlines` table), the versions of the outline of an
    `InstitutionCourse`, each one in force from a term, and the one that is not published yet.
  - `outline_content.py`: `read_content()`, the checks of its fields, whose errors stop the load, and
    `outline_warnings()`, what it lacks, also the contents without objectives and the objectives
    without contents. A new field goes to `OUTLINE_FIELDS`, `CHECKS`, and
    `tools/schemas/outline.schema.json`. Its code, name, credits, and requisites are the ones of the
    study plan: never store them in it.
  - `outline_controller.py`: `OutlineController`, the page of an outline (`/outline/<id>`), public
    once it is published, and its publication from a term and withdrawal by who manages the unit of
    the course, logged as `course_outline`. `outline_page.py`: `OutlineText`, its content in the
    language of the user (`templates/outline.html`). Take the outline of a course in a term from
    `CourseOutline.in_force()`, never the last one.
  - `plans_file.py`: `PlansFile(ConfigFile)`, the `curriculum.yaml` of the root of a repo, the list
    of its study plans, each one with its curriculum or the include of its file.
    `curriculum_file.py`: `CurriculumFile`, the curriculum of a plan, its courses and their
    outlines, from that list or from a file that the user sends. `curriculum_load.py`:
    `CurriculumLoad(PlanReader)`, what it changes in its plan, and its storage;
    `curriculum_load_controller.py`: `CurriculumLoadController`, which shows it first
    (`templates/curriculum_load.html`) and stores it when the user confirms (see "Load of a
    curriculum" in `design/readme.adoc`).
  - `linked_map.py`: `link_course()`, the concept map of a course in the sections: the one of the
    outline in force in their term, or else the one of its repo, linked with the ones of the courses
    that its study plan requires (`required_courses()`). `course_place.py`: `CoursePlace`, the course
    of the institution and the date that give them. `map_change.py`: `OutlineChange`, which stops a
    publication that would take assessed concepts from a section, and `refresh_grades()`. Call it
    after the commit of a change of the requisites, and `renew_curriculum()` of the institution in
    the transaction of any change of its plans or outlines out of `find_for_change()`, or the workers
    keep the old concepts (see "Concepts of the outlines" in `design/readme.adoc`).
- `src/syllabi/`: package with the letters to the students of the sections (#262, _carta al
  estudiante_, imported as `syllabi.syllabus_page`...), see "Letters to the students" in
  `design/readme.adoc`. Call them syllabi in the code.
  - `section_syllabus.py`: `SectionSyllabus` (`section_syllabi` table), what the professors write in
    the letter of a section, its methodology and its references, and `write_syllabus()` and
    `take_syllabus()`, which give them to the sections of a team. `course_section.py` imports it, so
    it imports no module of the sections. `syllabus_form.py`: `SyllabusForm`, and the letter that a
    new section suggests.
  - `syllabus_page.py`: `Syllabus`, the letter (`templates/syllabus.html`), made each time from the
    outline, the offer, the people, the assessment, and the dates of the section: never copy them in
    it. `syllabus_schedule.py`: its weeks, with the contents that open, what closes, and the
    assessment tasks.
  - `syllabus_reader.py`: `SyllabusReader`, who opens the letter of each section, and who sees the
    emails of its assistants. The letter is not public, so ask it before showing a link to one.
  - `syllabus_controller.py`: `SyllabusController`, the page, and the changes of the texts, logged
    as `section_syllabus`, never with them.
- `src/students/`: package with the students of the degrees (#256, imported as
  `students.plan_student`...), see "Students of the degrees" in `design/readme.adoc`. Their student
  codes, names, and emails are personal data: only who manages the unit sees them, and never log
  them, only ids and counts.
  - `institution_student.py`: `InstitutionStudent` (`institution_students` table: student code,
    name, email, and account, if any), once in each institution, and `link_students()`, which gives
    them the account of who logs in with their email. Never create accounts for them.
  - `plan_student.py`: `PlanStudent` (`plan_students` table), the plan of a degree where a student
    is, one in each degree. A plan with students is never deleted. After a change that takes a
    student from a plan call `delete_unused_students()`.
  - `student_controller.py`: `student_tab()`, the _Students_ tab of the page of a unit
    (`?students=<plan id>`, `templates/student_macros.html`), which does not exist for who does not
    manage the unit, and `StudentController`, the corrections and removals, logged as
    `plan_student`, with `StudentForm` (`student_form.py`).
  - `admission.py`: `Admission`, who may enroll by themselves in the sections (#260): the SQL
    condition of the ones that the user finds (`condition()`), and why they may not enroll in one
    (`obstacle()`). Change both at once, and never enroll a user who asks for it without them. The
    requisites only warn (see "Enrollment by study plan" in `design/readme.adoc`).
  - `course_attempt.py`: `CourseAttempt`, each time that a student took a course: an enrollment
    with its grade, or the grade of a deleted section. `attempts_of()` has the ones of some users in
    an institution, without the withdrawn sections nor the complementary and free courses, `attempts_by_course()` the
    ones of the courses of a plan, and `state()` whether the student passed it. Read the grades of
    the courses with them, never from `CourseGrade` alone.
  - `plan_progress.py`: `plan_progress()`, the table of that tab with the last grade of each student
    in each course (`static/js/admin/plan-progress.js`), only for who heads the unit
    (`UnitAccess.sees_grades()`): the others who manage it get the list without grades
    (`static/js/admin/plan-student-list.js`). See "Grades of the students of the degrees" in
    `design/readme.adoc`.
  - `student_plan.py`: `StudentPlan`, a study plan in the home page of its student
    (`templates/student_plan_macros.html`), with the state of each course (`ATTEMPT_STATES`), the
    requisites that they lack, and the schedule of the week of the student (`week_schedule()`), see
    "Study plans of a student" and "Schedule of a student" in `design/readme.adoc`.
  - `student_term.py`: `student_terms()`, the terms where a student took courses (`StudentTerm`),
    with their attempts, and `shown_term()`, the one that their schedule shows at first.
  - `student_import.py`: `StudentImport`, the students of a CSV or TSV file as the plan would have
    them, read as the class lists (`courses/class_list.py`) and checked with `StudentForm`;
    `student_import_controller.py`: `StudentImportController`, which shows them first
    (`templates/student_import.html`) and stores them when the user confirms it.
- `src/email_proof.py`: whose the emails are: `find_owners()`, the accounts of some emails, and
  `own_emails()`, the ones of a user. An email of an institution with an active single sign-on
  provider is only of the account that proved it. Never find the account that gets what others
  prepared for an email by `User.email` (see "Owners of the emails" in `design/readme.adoc`).
- `src/login_tasks.py`: `after_login()`, what a user who has just logged in gets, with a password or
  with single sign-on: the invitations to sections and the students of the degrees with their email.
  `UserForm.log_in()` (given by `main.py`, since `users.py` cannot import it) and
  `SsoController.callback()` call it. Put there what else depends on a login.
- `src/offers/`: package with the offers of courses of the study plans (#249, imported as
  `offers.plan_offer`...), see "Offers of courses" in `design/readme.adoc`.
  - `plan_offer.py`: `PlanOffer` (`plan_offers` table: the plan, year, term, and what its sections
    start with), in preparation until it is published, and `offers_of()`, the ones of a unit. A
    plan with offers is never deleted. The ones of complementary and free courses
    (`is_extracurricular`) may be of a year,
    or permanent, without year nor term: write their terms with `term_name()`. `offer_form.py`:
    `OfferForm`, and `FreeOfferForm`, the one of these offers (`form_of()`). See "Offers of free
    courses" in `design/readme.adoc`.
  - `offer_controller.py`: `OfferController`, the changes of the offers, logged as `plan_offer`,
    which answer the table again (`templates/offers.html`), and what the _Offer_ tab of the page of
    a unit shows (`offer_tab()`, `chosen_offer()`, `offer_view()`). `offer_copy.py`: `OfferCopy`, the
    sections and coordinators of an offer that its copy in another term takes. Its professors find
    the sections in their home page once it is published, see "Sections of an offer for their
    professors" in `design/readme.adoc`.
  - `offered_course.py`: `OfferedCourse`, a course of an offer with its sections
    (`offered_courses()`): the ones that the unit itself teaches (`taught_courses()`), and the ones
    that left the plan with sections. `other_courses()` gives the ones that other units teach and
    published, which the page only shows: never change them from the offer, nor give them to
    `offered_courses()`, which tells what the offer may change. `OfferedSection.find()` finds a section of an offer,
    `new_section()` makes one with what it takes from the unit and the offer, and `next_numbers()`
    suggests its number, from 999 down in the offers of
    complementary and free courses.
  - `offered_section_controller.py`: `OfferedSectionController`, the changes of the sections, logged
    as `offered_section`, which answer again their two views, a table and the curriculum of the plan
    (`templates/offered_sections.html`, `templates/offered_section_macros.html`), with
    `OfferedSectionForm` (`offered_section_form.py`) and the search of their professors
    (`professor_search.py`). See "Sections of an offer" in `design/readme.adoc`.
  - `teaching_team.py`: `TeachingTeam` (`teaching_teams` table), who coordinates a course of an
    institution in a term (#176), whatever unit or campus offers its sections, another one for its
    sections of each `kind`, and `find_teams()`.
    They change the settings and assessment of all those sections (`courses/section_team.py`,
    `courses/scheme_owner.py`), and see no students of the ones that they do not teach, but their
    names and grades if the institution and the unit let them (`gives_grades()`, #255): keep it so.
    `coordinator_controller.py`: `CoordinatorController`, which names
    the coordinator (`CoordinatorForm`, `coordinator_form.py`), logged as `teaching_team`. The teams
    are of no offer: `own_teams()` and `move_teams()` (`offered_course.py`) find the ones to delete
    with an offer, or to take with it to another term. See "Teaching teams" in
    `design/readme.adoc`.
  - `degree_search.py`: the careers that a section may be reserved for (`reservable_degrees()`), the
    ones that have its course, and their search in its form (see "Reserved sections" in
    `design/readme.adoc`).
  - `section_import.py`: `SectionImport`, the sections of a CSV or TSV file as the offer would have
    them, new or changed, checked with `OfferedSectionForm`, without the courses and professors that
    VygOJ does not have. It never deletes sections nor removes professors; `section_import_controller.py`: `SectionImportController`, which shows them first
    (`templates/section_import.html`) and stores them when the user confirms it. See "Import of
    sections" in `design/readme.adoc`.
  - `week_schedule.py`: `week_schedule()`, the courses of the plan of an offer with their neighbors,
    the ones of the same term in an emphasis, their corequisites, and the lessons of their sections,
    which the client draws, and `section_view()`, a section with its lessons, which the schedule of
    a student shares. See "Week schedule" in `design/readme.adoc`.
- `src/repos/`: package with the git repos of the users (imported as `repos.git_repo`...).
  - `git_repo.py`: `GitRepo`, the operations on git repos shared by student repos and professor
    repos (commit files at the end of a branch, versions, read, archive, merge
    branches, copy with a working tree, push over SSH only, and `pack()` of the loose objects
    with `git gc --auto`, with the lowest priority), `bounded_git()`, which kills git beyond a
    size of its output (`run_bounded()`), `check_ssh_url()` for the remotes of users,
    `user_folder()`, the folder `DATA_FOLDER/user/<username>` with the repos of each user,
    `jobs_pattern()`, the files of the jobs of every user, `is_bare_repo()`, and
    `folder_size()`, the bytes of the files of a folder, without following symbolic links.
  - `git_tree.py`: `GitTree`, the files of a commit of a repo read from its objects, without a
    working tree: folders listed with `cat-file --batch-check` and `ls-tree` (bounded by
    `MAX_TREE_SIZE`, names checked), or many at once with every folder inside them
    (`list_trees()`, one `ls-tree -r` bounded by `MAX_LISTING_SIZE`), entries by their mode
    (`TreeEntry`: file, folder, link, or other; only regular files are read), files read in one
    process (`prefetch()`), a folder extracted to the disk, bounded (`extract()`, for
    `asciidoctor`), and the id of the tree of a folder (`folder_id()`, which changes when a file
    inside it changes); and `normal_path()`, which refuses paths that go out of the repo. Courses,
    problems, and their media files are read with it (see "Versions of courses" in
    `design/readme.adoc`).
  - `disk_space.py`: the disk that the users take: `RepoQuota`, the part of
    `STUDENT_REPO_MAX_SIZE` that a student repo takes, from its size stored after each run or
    save (a full repo gets no more commits), `pack_student_repo()`, which packs and measures it
    after the answer of a run or save that committed, `disk_low()`, the free space of the disk of
    `DATA_FOLDER` below `DATA_FOLDER_MIN_FREE` after deleting the expired zips, which stops the
    commits, the code of the log, and the jobs that write, and `DiskReport`, the warnings of
    the administrators in the Reports and Users pages, which the header counts (see "Student repos" in
    `design/readme.adoc`).
  - `student_repo.py`: `StudentRepo(GitRepo)`, the bare git repo with the solutions that each
    user submits as a student, in `DATA_FOLDER/user/<username>/student_repo`
    (`STUDENT_REPO_NAME`), created at login, with a branch per problem and section code
    (`problems/<course>/<section code>/<problem>`) and a commit per run or save with new code or
    test cases (`save_run()`, which returns the `student_commit` of the log and whether it is
    new), the test cases that the
    user writes for each problem (`info.yaml` of its folder, `yaml_of_tests()`), the versions of
    the slider of the editor, the language of the last version (`last_language()`, for the
    review of a professor), the last problem of a course (the course page scrolls to it), the
    `main` branch that merges the problems for copies and pushes, and the origin of the user. It
    runs git through `subprocess` with plumbing commands and a timeout, and validates names of
    courses, problems, files, section codes, and commits before they become refs or paths (see
    "Student repos"
    in `design/readme.adoc`).
  - `professor_repo.py`: `ProfessorRepo` (`professor_repos` table: URL and folder of each repo of
    a professor) and `CourseRepo(GitRepo)`, its clone in `DATA_FOLDER/user/<username>/<repo>`, a
    bare repo that the judge only reads: clone and pull of `main` over SSH only, without the git
    config of the server, and its configuration file bounded (`read_catalog()` of a commit).
    The commits that sections show have refs, `refs/sections/<commit>` (`keep_commit()`,
    `release_commit()`, `section_commits()`), so a push with force and `git gc` never delete
    them. Its pages converted by `asciidoctor` are in `cache/<repo>` of the folder of the user
    (`cache_folder()`, `pages/page_cache.py`), deleted with the clone. `store_size()`
    stores the bytes of the clone (`repo_size`) after each clone or pull. `convert_clone()`
    converts the clones made before they were bare (`manage.py bare-repos`, to remove later).
    In development only, with `FLASK_DEBUG` and folders in `REPO_LOCAL_ORIGINS`
    (`local_origins_enabled()`), the URL may be the folder of a working copy (`local_origin()`):
    its pull fetches its `HEAD` and commits its working tree to the clone
    (`clone_from_folder()`, `pull_from_folder()`, `snapshot_folder()`), never writing to it
    (see "Local origins" in `design/readme.adoc`).
  - `repo_controller.py`: `RepoController`, the routes of the Repositories section of the home
    page (`/user/repo...`, script `static/js/user/repos.js`), the professor repos only for
    professors.
  - `repo_jobs.py`: `RepoJob`, the background jobs of a student repo (zip of the last solutions,
    zip of a copy with history, push) and of each professor repo (`pull_<id>`: clone or pull,
    sync its courses, and convert their pages with the time left, `prepare_pages()`, which never
    fails the pull): started as `manage.py repo-job` processes with `nice` 19 and a time
    limit, with their state in `DATA_FOLDER/user/<username>/jobs/` and a lock per job, a minute
    apart (5 seconds for local origins), or in the foreground (`run_here()`, `manage.py pull`).
    They do not check the size of the student repo, which the runs bound, and the ones that write
    do not start when the disk is low.
  - `ssh_key.py`: `UserKey`, the SSH key pair of each user, never shared between users (see
    "Repositories section" in `design/readme.adoc`).
- `src/data_table.py`: `DataTable`, a page of the rows of a SELECT searched, filtered
  (`column:value`), sorted (with pinned columns as the first sort keys), and split in pages in the
  server with the parameters of the URL (`q`, `sort`, `pin`, `page`, `size`), and `Column`, each
  searched or sorted column. Templates show it with the macros `list_search`, `column_header`, and
  `list_pages` of `macros.html`. The users page of administrators (`USER_COLUMNS`) and the sections
  of a unit (`SECTION_COLUMNS`) use it.
- `src/runs.py`: `Run` model (`runs` table) that limits the code runs of each user: one at a
  time, 5 seconds between them (`MIN_RUN_INTERVAL`), 120 per hour (`MAX_RUNS_PER_HOUR`), and the
  same submission answered with the stored result of the last run in the same section; and the
  load of the backends (`check_load()`): a run waits when every slot is taken (`JudgeBusy`), or,
  from `FAIR_SHARE_LOAD` percent of them, when the user took more than their fair share of the
  capacity in the last `FAIR_SHARE_WINDOW` seconds (see "Load of the backends" in
  `design/readme.adoc`).
- `src/backends.py`: `Backends`, the requests to the backends of `BACKENDS`: the runs, and their
  status, asked at the same time (`ask_all()`). The fields of a status are untrusted: read them with
  `status_text()`, `status_count()`, and `status_number()`.
- `src/backend_samples.py`: `BackendSample` (`backend_samples` table), the status of every backend
  each minute. Read the last sample instead of asking the backends: `summary()`, the status of the
  judge for the pages (`/status`, never with the addresses of the backends), `capacity()`, the sum
  of the `slots`, and `run_order()`, the random order in which a run tries them (a backend with all
  its slots taken answers 503, and the run goes to the next one, as when it cannot reach one; the
  ones that are down go last). `load_summary()` is the load of the last hour that the footer shows
  to logged users (`static/js/load-chart.js`): the load of a backend is the largest of its slots
  taken and the use of its processors (`load()`). Read the samples with `read_connection()` of
  `src/db.py`.
- `src/backend_monitor.py`: `MonitorController`, the page where the administrators monitor the
  backends (`/admin/monitor`), the parts of it that change (`/admin/monitor/state`), which the
  page asks for at the rate that the administrator chooses, with a new sample if the last one is
  old, and the days before today of a backend (`/admin/monitor/days`), which it asks for once.
  `src/load_history.py`: `DayLoad`, the load of a backend in each minute of a day, which
  `templates/monitor_macros.html` writes for the script that draws it (see "Monitor of the
  backends" in `design/readme.adoc`).
- `src/backend_sampler.py`: `BackendSampler`, the thread that takes the samples, started by the
  first request of each worker; a lock of PostgreSQL lets only one of them take each sample. A run
  that could not reach a backend calls `report_down()`. The tests remove it (`conftest.py`) and
  take the samples themselves (see "Samples of the backends" in `design/readme.adoc`).
- `src/activity_log.py`: activity log: `log_event(event, data, when, **cells)` appends a row to a
  monthly TSV in `DATA_FOLDER/log/` (`log-YYYYMM-events.tsv`) with fixed columns (`COLUMNS`, roles
  as letters, `ROLE_LETTERS`, and the `section_code` of every event of a course) and the fields of
  each event as JSON in `data`, and `append_code()` appends the files of a new run to the code
  file of the month (`log-YYYYMM-code.txt`, under `flock`), whose offsets go in the `src` field of
  the `run_new` event. Events are in `EVENTS`; document new events and data fields in
  `design/readme.adoc`. New kinds of materials add data fields, not columns. It also makes the
  zip archives of the log on demand: the log with tables for statistical software (`TABLES`), and
  the submissions in a folder per user, course, material, and time, with the statement, initial
  code, and test cases of the problem taken from its professor repo by the `problem_folder` and
  `course_commit` of each run (`git archive`, `ProblemFiles`). `LogController` serves them to
  administrators (`/admin/log`, `/admin/submissions`). The archive reads the code of each run
  without checking its sizes again, only its names: they were checked with the limits of
  `config.py` when it arrived, which the `start` events keep.
- `src/daily_activity.py`: `DailyActivity` (`daily_activity` table), what each user did each day in
  each section, by kinds (`KINDS`), counted from the events of the log when they are logged
  (`count_event()`, which `main.py` registers with `add_listener()` of `activity_log.py`), and
  `rebuild()`, which makes it again from the log (`make activity`). A new event that is activity of
  the users needs its column in `COUNTERS`. Read it with the methods of the class, which count the
  work shared by two sections once, and tell who has work that is only in a section
  (`own_workers()`). `LastActivity` tells how long ago a user was active.
- `src/db.py`: SQLAlchemy instance (PostgreSQL, URI in `SQLALCHEMY_DATABASE_URI` of
  `config/config.py`), with the `NAMING_CONVENTION` of the constraints and indexes that the models
  do not name (the names PostgreSQL gives them), and `is_id()`, which the `find()` of the models
  check before a query with an id of a URL: an id out of the range of the column fails the
  query. `commit_unique()` commits a row that another request may have stored meanwhile, and
  tells whether it did. `execute_apart()` runs a statement in a transaction of its own, so measures stored in the
  middle of a request (the sizes of repos) never commit its half-done changes. `read_connection()`
  gives a connection to read out of the models: the one that the session of the request has, or
  one returned at once. A request that takes a second connection while it keeps the first one may
  leave the pool empty, with every thread waiting for the others: do it only to write apart, and
  keep `MAX_CONNECTIONS` over `THREADS` of the `Makefile` by 2.
- `migrations/`: the migrations of the database (Alembic through Flask-Migrate, registered in
  `main.py`): `versions/` has a script per change of the schema, applied in order by
  `make database`; `env.py` runs them in one transaction with an advisory lock (see "Migrations"
  in `design/readme.adoc`).
- `src/manage.py`: command line to manage the frontend in the server. `admin [username]` creates
  an administrator, or resets the password of a user and makes it administrator (`make admin`);
  the first administrator is created here, and then administrators give and take the role of
  others in the web (never their own). It never changes the schema: `make database` does it
  before `make admin` and the servers start. Administrators import users from CSV or TSV files in
  `/admin/users` (`admin.py`).
  `log output.zip` and `submissions output.zip` write the archives of the activity log, and
  `activity` counts the activity of the users again from it, and makes the history of their grades
  (`make activity`). `grades` calculates the grades of the students in all the sections again
  (`make grades`).
  `repo-job kind username [repo_id]` runs a background job of `repo_jobs.py`, and
  `pull username repo` the pull of a professor repo in the foreground
  (`make pull REPO=user/repo`). `bare-repos` converts once the clones of professor repos made
  before they were bare, keeping the commits of their sections (to remove when every server
  converted them). `check-backends` reports a frontend that did not stop in order, compares the
  limits of the backends with `config.py` (`reports.py`), and logs the `start` event with both;
  `make` runs it before the servers start, and it returns 0 even with errors. Their logic is in
  `users.py`, `activity_log.py`, `daily_activity.py`, `courses/grade_history.py`,
  `courses/course_grade.py`, `repo_jobs.py`, and `reports.py`, so the web application can reuse
  it.
- `templates/`: Jinja2 templates. `base.html` is the layout, with the side panel of every page;
  pages extend it and fill blocks. Views pass data to templates in a single `it` object.
  `base.html` includes `site_header.html`, the header of the site with its menus, which takes the
  user from the session and the path to the page from `it.breadcrumbs`, without the home page, or
  else from `it.title` (see "Header of the site" in `design/readme.adoc`). The name of the site is
  only in `SITE_NAME` of `main.py`.
  Fragments that a script puts in the page (`question.html`, `problem_info.html`,
  `course_menu.html`, `unit_menu.html`, `deadline_menu.html`, `site_search.html`,
  `page_info.html`, `assessment_scale.html`, `deadline_cells.html`, `concept_suggestions.html`,
  `concept_requisites.html`) do not extend it.
  `macros.html`, `concept_macros.html` (the table of the concepts of a student, editable for the
  professor and read only in the course page), and `task_macros.html` (the tables of the tasks of
  the components of tasks of a student, the same) hold macros that pages import, as
  `course_header.html`, the header of a course that its page and the page of a section share, with
  the button that switches the professor between both views, and the buttons below it that choose
  the course or one of its sections (`section_choice`), `contents_macros.html`, the table of the
  contents of a course, which its page and the page of a student share, and `deadline_macros.html`,
  the cells of its Deadline column; a template with texts at its top level is imported `with
  context`, since Jinja keeps the module of a template imported without it, with the texts in the
  language of its first page.
- `config/defaults.py`: default value and explanation of every setting. `main.py` loads it, and
  then `config/config.py` (or the file of the `VYGOJ_CONFIG` environment variable, which the tests
  use): local, git-ignored settings that replace only the defaults that differ.
  Add new settings to `defaults.py` and read them with `app.config['NAME']`, without fallback
  values in the code.
- `tests/`: automated tests with pytest (configured in `pytest.ini`), described in
  `tests/readme.adoc`. `conftest.py` has the fixtures: a temporary PostgreSQL database with the
  migrations (`database`, emptied after each test, but for the rubric and scale of VygOJ), a data
  folder per test, `client` (Flask test client that sends the CSRF token and logs users in), users
  of each role (`make_user`, `student`, `professor`, `admin`), professor repos made in the data
  folder (`make_repo`, `course_repo` with the sample course of `support.py`), and `backend`, a fake
  backend that answers the runs. `support.py` has the helpers that tests share. `tests/browser/` has
  the tests of the client in a headless browser with Playwright (a package with its own
  `conftest.py`: the frontend served over HTTPS in a thread, the files of the CDNs cached, and the
  errors of the console checked).
- `langserv/`: the language server, a process of its own with its `Makefile` (port 7070),
  `config/`, and Docker image (`image/`). `src/main.py` accepts the WebSocket of each code editor
  with a key that `lang_server_key()` of `problem_controller.py` signs with `LANG_SERVER_SECRET`,
  and passes the LSP messages to a language server in a container without network (see
  `langserv/design/readme.adoc`).
- `vygdata/`, `data/`: runtime data (course repos, logs). Git-ignored.

## Commands

The common `make` rules (root `CLAUDE.md`) serve the frontend on `0.0.0.0:8080`. Extra rules:

```sh
make dev       # npm i (ESLint/Stylelint tooling for static/)
make lint      # Pylint (see root CLAUDE.md), then ESLint and Stylelint on static/ (make lint-static,
               # see static/CLAUDE.md). make -k lint runs the latter even if Pylint fails
make admin     # create an administrator or reset its password (make admin ADMIN=name)
make database  # apply the pending migrations to the database (make, release, server, service,
               # and admin run it first)
make backends-check  # compare the limits of the backends with config.py (make, release,
               # server, and service run it first; the reports go to /admin/reports)
make migration MSG="add the nickname of users"   # write the migration of the changed models
make check-repo REPO=~/dev/pexercises   # check a course repo with the schemas of tools/schemas/
make test      # all the tests: PostgreSQL running, and its user may create databases
make test-quick # only the tests that need no database nor browser, in a few seconds
make test-browser              # only the tests of the client in a browser (Playwright)
make test ARGS='-k login -x'   # options of pytest, e.g. select tests (-k), stop at the first failure
make test ARGS='tests/test_drafts.py tests/browser/test_review.py'   # only these files
```

Verify changes with the tests related to them (see the root `CLAUDE.md`), then by running
`make` and exercising the affected pages in a browser. Pages that run code also need the
backend and the engine image (see the root `CLAUDE.md`).

## Rules

- Python style is in the root `CLAUDE.md`. Section banners in this layer look like
  `# Courses ------...` padded to 100 columns.
- Controllers are classes with `@staticmethod` handlers called from routes in `main.py` (or in
  `units/unit_routes.py`). Keep
  routes thin and put logic in the controllers.
- Every change of a `db.Model` (tables, columns, types, constraints, indexes) comes with its
  migration in the same change: run `make database`, then `make migration MSG="..."`, and review
  the generated script before keeping it: renames look like a drop and an add (use
  `op.alter_column(..., new_column_name=...)` or `op.rename_table()`), new `NOT NULL` columns need
  a `server_default` or a data step, and data changes are written by hand. Test it with
  `make database` and `flask db downgrade` (in `src/`). Never edit a migration that is in `main`:
  write a new one. Keep the scripts within 100 columns.
- The tests related to a change of the frontend, its templates, its migrations, or `common/vyg`
  must pass after it; run the whole suite only in the cases of the root `CLAUDE.md`. Add
  tests for new behavior and fixed errors: requests through the `client` fixture for routes and
  pages (`test_pages.py` checks the HTML of every page), and tests without database for logic.
  A known weakness that is not fixed yet gets a test marked `xfail` with the number of its issue;
  when it is fixed, the test passes, pytest fails it, and the mark is removed.
- Tests never touch the database nor the `DATA_FOLDER` of `config/config.py`, nor contact backends
  or language servers: they use their own settings (`VYGOJ_CONFIG`), a temporary database, a data
  folder per test, and the `backend` fixture.
- pytest, Playwright, jsonschema, and referencing are tools of development: `TEST_DEPS` of the
  `Makefile`, installed only by the rules of the tests, lint, and `check-repo` (again after a change
  of the `Makefile`), never in `DEPS`. So the modules of `src/` never import `tools/check_repo.py`,
  which uses them and jsonschema (`tests/test_check_repo.py`).

## Security

The frontend is exposed to the Internet and handles untrusted input from students. In addition
to the general rules in the root `CLAUDE.md`:

- The grades of the students are confidential (#255): before showing one in a new place, take the rule
  from the table of "Who sees the grades" in `design/readme.adoc`, and add the place there. Neither
  administrators nor the heads of the units above the one of a degree see them.
- Validate and bound sizes of form fields, JSON bodies, query strings, and URL parameters (e.g.
  course/problem names) before using them.
- Never build file system paths from user input without normalizing them and checking they stay
  inside the intended folder (path traversal). Course and problem names map to files in
  `DATA_FOLDER`.
- Use SQLAlchemy queries with bound parameters; never format SQL strings.
- Jinja2 autoescaping must stay on. Use `|safe` only on content the server generated or sanitized
  (e.g. statements, which `sanitize_html()` cleans), never on raw user input.
- `/problem/<course>/<problem>/files/` and `/page/<course>/<page>/files/` serve only images,
  videos, and subtitles (`FILE_TYPES`) that are regular files inside the folder of the problem or
  of the file of the page, of up to `MAX_MEDIA_FILE_SIZE`, read from git into memory, with a
  strict CSP. Never widen them to other extensions: test cases, solutions, and the files that
  pages include live there.
- `CSRFProtect` checks every POST: forms carry the token with `form.hidden_tag()`, and `fetch()`
  calls send it in the `X-CSRFToken` header (see `data-csrf-token` in `problem.html`). New
  state-changing endpoints must be POST. Never change state on GET (e.g. `/logout` is POST).
- Keep Talisman enabled. If a new CDN is needed, add only that host to the CSP in `main.py`. The
  CSP forbids inline scripts, so templates have no `<script>` blocks.
- The answer keys and explanations of the questions of pages never reach the browser before the
  question closes: they are private attributes of `vyg.Question`, which `to_json()` skips, and
  `templates/question.html` shows views without them (`question_view()` of
  `src/pages/questions.py`). The only exception is the review of a student by the professor of
  their section (`src/courses/student_review.py`), which `StudentReview.find()` checks: the page
  has the keys of every question, hidden until the professor asks for them. The server checks
  that a question was drawn for the student and is open, and maps the options from the order of
  the student to the page. While a question is open, its matrices tell how many items are right,
  never which ones.
- The answers of anonymous surveys stay out of the activity log (the `answer` event has no
  `values` nor `scores`), and their professor sees only their totals, from
  `ANONYMOUS_MIN_ANSWERS` answers (`src/pages/survey_results.py`).
- Course repos are untrusted: read their files only through `GitTree` (`src/repos/git_tree.py`),
  from the objects of the clone by commit, with paths checked by `normal_path()` and sizes checked
  in their entries before reading them: never from the disk, never following symbolic links. The
  only exception is a local origin of development, whose working tree a pull commits to the
  clone first; keep it behind `local_origins_enabled()`. Answer errors with generic messages and
  log the details.
- The "Security" section of `design/readme.adoc` explains these controls; update it when they
  change.
- Keep `SESSION_COOKIE_SECURE` and `SESSION_COOKIE_HTTPONLY`. Store only minimal data in the
  session. Hash the passwords of users; never log or display them. The only exception is the
  enrollment password of a section, which a class shares: it is stored as it is, and only the pages
  of the section for its professor show it (#240), but it is never logged either.
- The data that the pages keep in the browser never reaches another user of it: end sessions with
  `end_session()` of `users.py` (`Clear-Site-Data`), keep the work of users only as encrypted
  drafts, and send pages with secrets (`data-draft-key`, the password of a section) with
  `Cache-Control: no-store` (see "Data in the browser" in `design/readme.adoc`).
- Limits per client (e.g. `LoginAttempt` in `users.py`) are stored in the database, because
  gunicorn workers do not share memory. Get the client address from `flask.request.remote_addr`,
  which `ProxyFix` corrects behind a reverse proxy (`TRUSTED_PROXIES` in `config.py`); never read
  `X-Forwarded-For` directly, clients can fake it.
- `requests` timeouts are in seconds. Handle `requests.exceptions.RequestException` so a down
  backend does not crash a page.

## Templates (HTML)

- Use semantic HTML5: `header`, `nav`, `main`, `article`, `section`, `aside`, `footer`,
  headings in order, `button` for actions and `a` for navigation, `label` linked to its control,
  and lists for lists. Do not use `div` when a semantic element fits.
- Name the role of elements with a class, or an `id` when they are unique in the page, also when
  no CSS or JS uses it yet: developers read the role in the markup, whatever language its text is
  in. Name every element that repeats among its siblings (the `fieldset`s of a form, the cells of
  a row) and every element whose role the element itself does not tell (`nav class="breadcrumbs"`,
  `details class="solution"`). Every `div` and `span` has a class or an `id`, unless a more
  semantic element fits: `p` for a text, `ul` for a list (also
  of cards), `dl` for names and values, `figure` and `figcaption` for an output with its title,
  `output` for the result of an action. Keep the markup compact: drop a wrapper `div` when a grid
  can place the elements without it.
- Every `img` needs a meaningful `alt` (empty `alt=""` only for decorative images), and icon-only
  buttons need `aria-label`.
- No inline `style` attributes or inline event handlers (`onclick`); styles go to `static/css/`
  and behavior to `static/js/`.
- Load page scripts as ES modules: `<script src="/js/..." type="module" async></script>`.
- One CSS class per component, in snake_case (e.g. `site_header`, `flash_messages`). CSS selects
  its parts by element (`.site_header h1`); a part whose role the element does not tell uses a
  more specific element (`dl` for names and values) or a short role class (`progress`). States
  go in standard or `data-*`/`aria-*` attributes (`hidden`, `open`, `aria-expanded`,
  `data-status`). See the CSS rules in `static/CLAUDE.md`.
