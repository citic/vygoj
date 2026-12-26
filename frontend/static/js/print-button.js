// The button of the pages made to be printed, the résumé of a user (resume.html) and the signature
// sheets of a section (signature_sheet.html): it opens the dialog of the browser that prints the
// page or saves it as a PDF file, with the print rules of printable.css
const button = document.getElementById('print');
button.hidden = false;
button.addEventListener('click', () => window.print());
