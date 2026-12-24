// The Résumé tab of the preferences (resume_macros.html): the buttons that add and remove the rows
// of its lists, up to the most rows that the server takes of each one
import FormRows from '../form-rows.js';

document.querySelectorAll('#resume_form .row_list').forEach((list) => {
  new FormRows(
    list.querySelector('.rows'),
    list.querySelector('.add_row'),
    list.dataset.name,
    Number(list.dataset.maxRows),
  ).start();
});
