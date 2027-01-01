""" The trees of the assessment schemes (#229, courses/assessment_scheme.py): the scheme of a
section, and the nested schemes that break down its components, and theirs, which several
sections may share. A change of the schemes of a tree (courses/assessment_form.py) is checked as a
graph of the schemes as the change would leave them (SchemeGraph): no scheme inside itself, nor
nested more than MAX_DEPTH levels below the scheme of a section, nor twice in a tree (the grades
of its tasks are of its components, so two components would share them), nor more than
MAX_BREAKDOWNS nested schemes in the tree of a section, and no graded task out of the tree of a
section that has its grades (lost_grades()). It also finds the sections that use some schemes
(sections_using()), the schemes with a name that a professor may choose (available_schemes()),
and the names that other schemes have (name_taken()), and deletes the schemes without name that
a change left unused (remove_unused()). The tree of a section has its own breakdowns
(courses/section_breakdown.py) in place of the ones of its team. courses/scheme_owner.py tells who
changes a scheme. See
"Assessment schemes" in design/readme.adoc """

from flask_babel import gettext

from courses.assessment_scheme import (MAX_BREAKDOWNS, MAX_DEPTH, SCHEME, TASKS,
    AssessmentComponent, AssessmentScheme)
from courses.course_section import CourseSection, section_code, taught_ids
from courses.section_breakdown import SectionBreakdown, own_breakdowns, section_scheme
from courses.task_grade import TaskGrade
from db import db
from offers.teaching_team import TeachingTeam

# Most schemes with a name in the lists of the page of a section
MAX_LISTED = 200

def ids_above(scheme_ids) -> set:
    """ Return the given ids of schemes with the ones of the schemes that have them nested """
    found = set(scheme_ids)
    parents = set(found)
    # The stored trees nest at most MAX_DEPTH levels, so a scheme has as many levels of parents
    for _ in range(MAX_DEPTH):
        parents = set(db.session.scalars(db.select(AssessmentComponent.scheme_id).where(
            AssessmentComponent.breakdown_id.in_(parents)))) - found
        if not parents:
            break
        found |= parents
    return found

def sections_using(scheme_ids) -> list:
    """ Return the sections whose tree of schemes has some of the schemes of the given ids, in
    the order of their ids: the ones whose scheme, or one of their own breakdowns, is one of them,
    or has one of them nested """
    found = ids_above(scheme_ids)
    return db.session.scalars(db.select(CourseSection).where(db.or_(
        CourseSection.assessment_scheme_id.in_(found),
        CourseSection.breakdowns.any(SectionBreakdown.scheme_id.in_(found))))
        .order_by(CourseSection.id)).all()

def sections_breaking_down(scheme_ids) -> list:
    """ Return the sections with some of the schemes of the given ids in the tree of one of their
    own breakdowns, in the order of their ids """
    return db.session.scalars(db.select(CourseSection).where(CourseSection.breakdowns.any(
        SectionBreakdown.scheme_id.in_(ids_above(scheme_ids)))).order_by(CourseSection.id)).all()

def section_label(section: CourseSection) -> str:
    """ Return the course and number of the section, as the pages name it to its professor """
    return gettext('%(name)s, section %(number)s', name=section.course_name,
        number=section.padded_number())

def available_condition(model, section: CourseSection, user_id: int):
    """ Return the SQL condition of the schemes, or of the rubrics or scales (model), that the
    professor of the given id, who configures the section, may choose for it: the ones that the
    sections that they teach made, and the ones of the teams of its course, in any term """
    taught = model.owner_section_id.in_(taught_ids(user_id))
    if section.offered_course_id is None:
        return taught
    return db.or_(taught, model.owner_team_id.in_(db.select(TeachingTeam.id)
        .where(TeachingTeam.course_id == section.offered_course_id)))

def available_schemes(section: CourseSection, user_id: int, nested: bool) -> list:
    """ Return the schemes with a name that the professor of the given id may choose for the
    section, the nested ones or the ones of sections, by their names, at most MAX_LISTED """
    return db.session.scalars(db.select(AssessmentScheme).where(
        available_condition(AssessmentScheme, section, user_id), AssessmentScheme.name.is_not(None),
        AssessmentScheme.nested.is_(nested)).order_by(db.func.lower(AssessmentScheme.name),
        AssessmentScheme.id).limit(MAX_LISTED)).all()

def choosable_trees(section: CourseSection, shown: AssessmentScheme | None,
        user_id: int) -> list:
    """ Return the schemes whose trees the form of the schemes of the section may choose from: the
    scheme of the section, its own breakdowns, and the given one that its page showed, if the
    professor of the given id may choose it for the section (available_schemes()) """
    trees = [section.assessment_scheme, section_scheme(section)]
    if shown is not None and shown.id != section.assessment_scheme_id and shown.id in {
            scheme.id for scheme in available_schemes(section, user_id, nested=False) }:
        trees.append(shown)
    return trees

def name_taken(name: str, scheme_id: int | None = None) -> bool:
    """ Return whether a scheme other than the one of the given id has the name, without regard
    to case """
    query = db.select(AssessmentScheme.id).where(
        db.func.lower(AssessmentScheme.name) == name.lower())
    if scheme_id is not None:
        query = query.where(AssessmentScheme.id != scheme_id)
    return db.session.scalars(query.limit(1)).first() is not None

def component_rows(scheme: AssessmentScheme) -> list:
    """ Return the components of the stored scheme as the rows of SchemeGraph """
    return [{ 'component_id': component.id, 'kind': component.kind, 'name': component.name,
        'task_count': component.task_count, 'breakdown': component.breakdown_id,
        'in_team': component.in_team } for component in scheme.components]

class SchemeGraph:
    """ The schemes as a change would leave them: the rows of the components of the schemes that
    it changes or makes, and the stored ones of the others, read when they are needed. A scheme is
    a key: the id of a stored one, or the ref of a new one (e.g. 'n1'), and a row is a dict with
    the component_id of a stored component (None for a new one), its kind, name, task_count, the
    key of its breakdown (None but for the components of schemes), and whether it is in_team """

    def __init__(self, planned: dict):
        """ The graph with the given rows of the schemes that a change changes or makes ({key:
        [row]}) """
        self.planned = planned
        self.heights = {}

    def rows(self, key) -> list:
        """ Return the rows of the scheme of the key: the planned ones, or the stored ones """
        if key not in self.planned:
            scheme = db.session.get(AssessmentScheme, key) if isinstance(key, int) else None
            self.planned[key] = component_rows(scheme) if scheme else []
        return self.planned[key]

    def section_key(self, section: CourseSection, key):
        """ Return the key of the scheme of the given key as the section sees it, with its own
        breakdowns in the components that stay out of the team """
        own = own_breakdowns(section)
        if not own:
            return key
        own_key = (key, section.id)
        self.planned[own_key] = [{ **row, 'kind': SCHEME, 'task_count': None,
            'breakdown': own[row['component_id']].id }
            if row['component_id'] in own and not row['in_team'] else row
            for row in self.rows(key)]
        return own_key

    def section_keys(self, sections: list, key) -> list:
        """ Return the keys of the scheme of the given key as the sections see it, each one once:
        the one that they share, and the ones of the sections with their own breakdowns """
        return list(dict.fromkeys([key, *(self.section_key(section, key)
            for section in sections)]))

    def breakdowns(self, key) -> list:
        """ Return the keys of the breakdowns of the components of the scheme of the key """
        return [row['breakdown'] for row in self.rows(key)
            if row['kind'] == SCHEME and row['breakdown'] is not None]

    def height(self, key, path: tuple = ()) -> int:
        """ Return the levels of nested schemes below the scheme of the key (0 without them).
        Raise ValueError('cycle') if a scheme is inside itself, or ValueError('depth') beyond
        MAX_DEPTH levels, which also stops the walk """
        if key in path:
            raise ValueError('cycle')
        if len(path) > MAX_DEPTH:
            raise ValueError('depth')
        if key not in self.heights:
            self.heights[key] = max((1 + self.height(child, (*path, key))
                for child in self.breakdowns(key)), default=0)
        return self.heights[key]

    def check(self, key, nested: bool) -> str | None:
        """ Return the error of the tree of the scheme of the key, or None: a scheme inside
        itself, too many levels (MAX_DEPTH below the scheme of a section, so one less below a
        nested one), a scheme twice, or too many nested schemes """
        try:
            height = self.height(key)
        except ValueError as error:
            if str(error) == 'cycle':
                return gettext('A scheme cannot break down a component of itself, nor of a scheme'
                    ' that breaks down one of its components.')
            height = MAX_DEPTH + 1
        if height > MAX_DEPTH - (1 if nested else 0):
            return gettext('Schemes nest at most %(levels)d levels below the scheme of the'
                ' section.', levels=MAX_DEPTH)
        if len(self.keys(key)) > MAX_BREAKDOWNS + 1:
            return gettext('The assessment of a section has at most %(count)d nested schemes.',
                count=MAX_BREAKDOWNS)
        if self.repeats(key):
            return gettext('A nested scheme breaks down only one component of a tree, since its'
                ' tasks have the same grades.')
        return None

    def repeats(self, key) -> bool:
        """ Return whether a scheme is twice in the tree of the scheme of the key, which has no
        cycles and at most MAX_DEPTH levels, so the walk of its paths is bounded """
        seen, pending = set(), [key]
        while pending:
            current = pending.pop()
            if current in seen:
                return True
            seen.add(current)
            pending += self.breakdowns(current)
        return False

    def keys(self, key) -> list:
        """ Return the keys of the schemes of the tree of the scheme of the key, each one once,
        in the order of the pages, at most MAX_DEPTH levels below it """
        found, pending = [], [(key, 0)]
        while pending:
            current, depth = pending.pop()
            if current in found:
                continue
            found.append(current)
            if depth < MAX_DEPTH:
                pending += [(child, depth + 1) for child in reversed(self.breakdowns(current))]
        return found

    def task_total(self, key) -> int:
        """ Return the number of tasks of the components of tasks of the tree of the scheme of the
        key """
        return sum(row['task_count'] or 0 for current in self.keys(key)
            for row in self.rows(current) if row['kind'] == TASKS)

    def task_components(self, key) -> set:
        """ Return the ids of the stored components of tasks of the tree of the scheme of the
        key """
        return { row['component_id'] for current in self.keys(key)
            for row in self.rows(current)
            if row['kind'] == TASKS and row['component_id'] is not None }

def lost_grades(graph: SchemeGraph, roots: dict) -> list:
    """ Return the components of tasks with grades of the given sections that the change of the
    graph leaves out of their trees ({section: key of its scheme after the change}), as
    [(component, section)] in the order of the sections and of the ids of the components. The
    grades of a section are only in the tree of its scheme, since no change leaves them out """
    before = { section: section_scheme(section).task_components() for section in roots }
    graded = TaskGrade.graded_sections({ component.id for components in before.values()
        for component in components })
    lost = []
    for section, key in roots.items():
        ids = graded.get((section.course_name, section_code(section)), set())
        kept = graph.task_components(graph.section_key(section, key))
        lost += [(component, section) for component in before[section]
            if component.id in ids and component.id not in kept]
    return lost

def abandoned_condition(model, section_ids):
    """ Return the SQL condition of the schemes, or of the rubrics or scales (model), that are
    deleted once nothing uses them: the ones that deleted sections and teams left (#97), which
    nobody may choose anymore, and the ones without name of the teams and of the sections of the
    given ids """
    return db.or_(
        db.and_(model.owner_section_id.is_(None), model.owner_team_id.is_(None)),
        db.and_(model.name.is_(None), db.or_(model.owner_team_id.is_not(None),
            model.owner_section_id.in_(section_ids))))

def remove_unused_breakdowns(section_ids) -> None:
    """ Delete the own breakdowns of the sections of the given ids for the components that are not
    out of the team in the scheme that they use now, or that have that breakdown for the team
    too """
    used = db.select(AssessmentComponent.id).join(CourseSection,
        CourseSection.assessment_scheme_id == AssessmentComponent.scheme_id).where(
        CourseSection.id == SectionBreakdown.section_id,
        AssessmentComponent.id == SectionBreakdown.component_id,
        AssessmentComponent.in_team.is_(False),
        AssessmentComponent.breakdown_id.is_distinct_from(SectionBreakdown.scheme_id))
    changed = db.session.scalars(db.delete(SectionBreakdown).where(
        SectionBreakdown.section_id.in_(section_ids), ~used.exists())
        .returning(SectionBreakdown.section_id),
        execution_options={ 'synchronize_session': False }).all()
    for section_id in set(changed):
        db.session.expire(db.session.get(CourseSection, section_id), ['breakdowns'])

def remove_unused(section_ids=()) -> None:
    """ Delete the schemes that neither a section nor a component uses anymore, after a change of
    the ones of the sections of the given ids, or after the deletion of a section
    (abandoned_condition()): their tasks have no grades. A deleted scheme may leave its nested ones
    unused, so it repeats for each level """
    if section_ids:
        remove_unused_breakdowns(section_ids)
    used_by_sections = db.select(CourseSection.assessment_scheme_id)
    used_by_breakdowns = db.select(SectionBreakdown.scheme_id)
    used_by_components = db.select(AssessmentComponent.breakdown_id).where(
        AssessmentComponent.breakdown_id.is_not(None))
    for _ in range(MAX_DEPTH + 1):
        unused = db.session.scalars(db.select(AssessmentScheme).where(
            abandoned_condition(AssessmentScheme, section_ids),
            AssessmentScheme.id.not_in(used_by_sections),
            AssessmentScheme.id.not_in(used_by_breakdowns),
            AssessmentScheme.id.not_in(used_by_components))).all()
        if not unused:
            break
        for scheme in unused:
            db.session.delete(scheme)
        db.session.flush()
