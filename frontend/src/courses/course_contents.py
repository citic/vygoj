""" The contents of a course in the order and with the numbers of the course page """
# Types of the materials that the course page links, and that their pages link to the ones before
# and after them in the course: problems and pages
MATERIAL_TYPES = ('problem', 'page')

def enabled_contents(contents: list) -> list:
    """ Return the contents without the disabled ones (their type starts with '_'), which the course
    page does not list """
    return [item for item in contents if not item.type.startswith('_')]

def numbered_contents(contents: list, prefix: str = ''):
    """ Yield the sections, problems, and pages in the contents as (number, material), each section
    before its contents, numbered as on the course page (e.g. '3.7.4'), without the disabled
    ones """
    for index, item in enumerate(enabled_contents(contents), 1):
        number = f'{prefix}{index}'
        yield number, item
        if item.type == 'section':
            yield from numbered_contents(item.contents, f'{number}.')

def list_materials(contents: list, hidden: set = frozenset()) -> list:
    """ Return the problems and pages in the contents as (number, material), as numbered_contents(),
    without the ones of the hidden names (drafts), which keep the numbers of the others, so the
    professor and the students see the same ones """
    return [(number, item) for number, item in numbered_contents(contents)
        if item.type in MATERIAL_TYPES and item.name not in hidden]
