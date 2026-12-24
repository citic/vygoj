// The page of a résumé (resume.html): its button opens the dialog of the browser that prints it or
// saves it as a PDF file, with the print rules of resume.css
const button = document.getElementById('print');
button.hidden = false;
button.addEventListener('click', () => window.print());
