import setupTableFile from '../table-file.js';

// Pages of the administration with a file to import: the users, the academic units, the courses of
// a study plan, its students, or the sections of an offer
document.querySelectorAll('.table_file input[type="file"]').forEach((input) => {
  setupTableFile(input);
});
