// Toolbar for a Monaco editor: <editor-toolbar for="code_editor"></editor-toolbar>
// The icons are ligatures of the Material Symbols font that the page loads. The page may add
// menus to it: a .toolbar_menu with a button and a form of radio buttons, its options
import _ from '../i18n.js';

// [action, title, icon]
const buttons = [
  ['cut', _('Cut'), 'content_cut'],
  ['copy', _('Copy'), 'content_copy'],
  ['paste', _('Paste'), 'content_paste'],
  ['undo', _('Undo'), 'undo'],
  ['redo', _('Redo'), 'redo'],
  ['clear', _('Clear all'), 'backspace'],
  ['revert', _('Revert to initial code'), 'restart_alt'],
  ['fullscreen', _('Fullscreen'), 'fullscreen'],
];

class EditorToolbar extends HTMLElement {
  connectedCallback() {
    this.role = 'toolbar';
    // Elements instead of HTML, because the titles are translations sent by the server
    this.prepend(...buttons.map(([action, title, icon]) => {
      const button = document.createElement('button');
      button.type = 'button';
      button.id = `${action}_button`;
      button.className = 'material-symbols-outlined';
      button.dataset.action = action;
      button.title = title;
      button.ariaLabel = title;
      button.textContent = icon;
      return button;
    }));
    // Only the buttons have an action; a click on a menu must not focus the editor
    this.addEventListener('click', (event) => event.target.dataset.action && this.run(event.target.dataset.action));
    this.querySelectorAll('.toolbar_menu').forEach((menu) => this.setupMenu(menu));
    // The fullscreen button changes its icon and title when entering or leaving, also with Esc
    document.addEventListener('fullscreenchange', () => {
      const button = this.querySelector('#fullscreen_button');
      button.textContent = document.fullscreenElement ? 'fullscreen_exit' : 'fullscreen';
      button.title = document.fullscreenElement ? _('Exit fullscreen') : _('Fullscreen');
      button.ariaLabel = button.title;
    });
  }

  // A menu shows its options only while it is open (aria-expanded of its button). Its button opens
  // it with the focus on the chosen option, so the arrows choose another one, and not the editor,
  // which would take them, and closes it. Choosing with a click, Enter, or Space closes it and goes
  // back to the editor, Escape goes back to its button, and the focus leaving it closes it
  setupMenu(menu) {
    const button = menu.querySelector(':scope > button');
    const form = menu.querySelector('form');
    button.ariaHasPopup = 'true';
    button.ariaExpanded = 'false';
    const close = (focus) => {
      button.ariaExpanded = 'false';
      focus?.focus();
    };
    // The editor is read when it is needed: it may not exist yet when the toolbar connects
    const editor = () => document.getElementById(this.getAttribute('for')).editor;
    // A click on the button keeps the focus where it is, so an open menu does not lose it and
    // close before the click, which would open it again
    button.addEventListener('mousedown', (event) => event.preventDefault());
    button.addEventListener('click', () => {
      if (button.ariaExpanded === 'true') {
        close(editor());
        return;
      }
      button.ariaExpanded = 'true';
      (form.querySelector(':checked') ?? form.querySelector('input'))?.focus();
    });
    // Pressing the mouse on an option keeps the focus in the menu too: the text of an option is a
    // label, which takes no focus, so the focus would leave the menu and close it before the click,
    // which would not reach the option
    form.addEventListener('mousedown', (event) => event.preventDefault());
    // Arrows also click the radio buttons that they check, but without a count of clicks (detail)
    form.addEventListener('click', (event) => event.detail > 0 && close(editor()));
    form.addEventListener('keydown', (event) => {
      if (event.key === 'Enter' || event.key === ' ') {
        // Enter would submit the form, which reloads the page
        event.preventDefault();
        close(editor());
      } else if (event.key === 'Escape') {
        close(button);
      }
    });
    form.addEventListener('submit', (event) => event.preventDefault());
    menu.addEventListener('focusout', (event) => menu.contains(event.relatedTarget) || close());
  }

  async run(action) {
    const { editor } = document.getElementById(this.getAttribute('for'));
    const model = editor.getModel();
    const selection = model.getValueInRange(editor.getSelection());
    // Writes the text in the selection or range as its own step in the history, so Undo reverts it
    const write = (text, range = editor.getSelection()) => {
      editor.pushUndoStop();
      editor.executeEdits('toolbar', [{ range, text }]);
      editor.pushUndoStop();
    };
    const actions = {
      cut: async () => { await navigator.clipboard.writeText(selection); write(''); },
      copy: () => navigator.clipboard.writeText(selection),
      paste: async () => write(await navigator.clipboard.readText()),
      undo: () => editor.trigger('toolbar', 'undo'),
      redo: () => editor.trigger('toolbar', 'redo'),
      // The native dialogs of the browser are enough for a simple confirmation
      // eslint-disable-next-line no-alert
      clear: () => window.confirm(_('Do you want to clear all the code of this file?')) && write('', model.getFullModelRange()),
      // Fullscreen for the tab control of the editor (e.g. with the tabs of the files of a
      // solution) or for the parent, so the toolbar and the editor stay together
      fullscreen: () => (document.fullscreenElement ? document.exitFullscreen()
        : (this.closest('tab-control') ?? this.parentElement).requestFullscreen()),
    };
    try {
      await actions[action]?.();
    } catch {
      // eslint-disable-next-line no-alert
      window.alert(_('The browser blocked the clipboard. Use Ctrl+X, Ctrl+C or Ctrl+V.'));
    }
    editor.focus();
  }
}

customElements.define('editor-toolbar', EditorToolbar);
