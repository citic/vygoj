""" Helpers of the tests of the client in a browser: logging users in, waiting for a state of a
page, answering its confirmations, the forms that fit in its width, the edges and colors of its
elements, and the code of the Monaco editors of the pages """
import json
import time

from playwright.sync_api import Locator, Page, expect

import support

# Seconds that the helpers wait for a state of a page: Monaco takes a while the first time
TIMEOUT = 30
# Height in pixels of the header of the site, which stays at the top of the window in every page but
# the one of a problem (--header-size of site.css)
HEADER_HEIGHT = 48

def log_in(page: Page, user: support.TestUser):
    """ Log the user in with the login form of the site, and wait for the home page """
    page.goto('/user')
    page.fill('#email', user.username)
    page.fill('#password', user.password)
    page.click('#login_button')
    page.wait_for_url('**/')

def wait_for(page: Page, expression: str):
    """ Wait until the JavaScript expression is true in the page. Page.wait_for_function() would
    evaluate it with eval() inside the page, which its CSP forbids """
    deadline = time.monotonic() + TIMEOUT
    while not page.evaluate(expression):
        if time.monotonic() > deadline:
            raise AssertionError(f'{expression} was not true after {TIMEOUT} seconds')
        page.wait_for_timeout(50)

def answer_confirmations(page: Page) -> list:
    """ Cancel the first confirmation that the page asks for, and accept the next ones. Return the
    list where their questions are added """
    questions = []
    def answer(dialog):
        questions.append(dialog.message)
        if len(questions) == 1:
            dialog.dismiss()
        else:
            dialog.accept()
    page.on('dialog', answer)
    return questions

def check_forms_fit(page: Page, buttons: Locator, count: int):
    """ Check that the form that each one of the buttons opens, and the page, fit in the width of
    the window """
    width = page.viewport_size['width']
    expect(buttons).to_have_count(count)
    for index in range(count):
        buttons.nth(index).click()
        box = page.locator('.floating_form').bounding_box()
        assert box['x'] >= 0 and box['x'] + box['width'] <= width
        assert page.evaluate('document.documentElement.scrollWidth') <= width
        page.keyboard.press('Escape')

def right_edge(element: Locator) -> int:
    """ Return where the element ends in the width of the page, in pixels """
    return round(element.evaluate('(element) => element.getBoundingClientRect().right'))

def backgrounds(cells) -> list:
    """ Return the background colors of the cells of the locator """
    return cells.evaluate_all(
        '(cells) => cells.map((cell) => getComputedStyle(cell).backgroundColor)')

def editor_code(page: Page, editor: str = 'code_editor') -> str:
    """ Return the code of a Monaco editor of the page, once it is ready """
    wait_for(page, f'document.getElementById({json.dumps(editor)})?.editor?.getModel()')
    return page.evaluate(f'document.getElementById({json.dumps(editor)}).editor.getValue()')

def set_editor_code(page: Page, code: str, editor: str = 'code_editor'):
    """ Write the code in a Monaco editor of the page, as the user does """
    editor_code(page, editor)
    page.evaluate('([id, code]) => document.getElementById(id).editor.setValue(code)',
        [editor, code])

def wait_for_code(page: Page, code: str, editor: str = 'code_editor'):
    """ Wait until a Monaco editor of the page has the code """
    wait_for(page, f'document.getElementById({json.dumps(editor)})?.editor?.getValue() === '
        f'{json.dumps(code)}')
