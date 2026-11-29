// Toolbar for a Monaco editor: <editor-toolbar for="code_editor"></editor-toolbar>
// The icons are ligatures of the Material Symbols font that the page loads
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
    // Only the buttons have an action; a click on the language list must not focus the editor
    this.addEventListener('click', (event) => event.target.dataset.action && this.run(event.target.dataset.action));
    // The fullscreen button changes its icon and title when entering or leaving, also with Esc
    document.addEventListener('fullscreenchange', () => {
      const button = this.querySelector('#fullscreen_button');
      button.textContent = document.fullscreenElement ? 'fullscreen_exit' : 'fullscreen';
      button.title = document.fullscreenElement ? _('Exit fullscreen') : _('Fullscreen');
      button.ariaLabel = button.title;
    });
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
