import setupTableFile from '../table-file.js';

// Pages of the administration with a file to import: the users, the academic units, or the courses
// of a study plan
document.querySelectorAll('.table_file input[type="file"]').forEach((input) => {
  setupTableFile(input);
});
