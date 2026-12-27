import HeadSearch from './head-search.js';

// The field of a new professor of an academic unit (professor_macros.html), which finds registered
// users as the one of the head of the unit. The server also tells the base unit of each one, as
// { unit, is_here }, which the form takes when the user chooses them (onChosen), or null while the
// text is not a user
export default class ProfessorSearch extends HeadSearch {
  // Function that takes the base unit of the chosen user
  onChosen;

  // The base units of the users found, by their usernames and emails in lowercase, Map
  bases = new Map();

  constructor(container, onChosen) {
    super(container);
    this.onChosen = onChosen;
  }

  begin(text) {
    // The error of the server about the chosen user gives the focus to the field, which must not
    // take them again, because that would clear the error
    if (text && text === this.chosen.text && this.state.textContent) {
      return false;
    }
    const asks = super.begin(text);
    if (asks) {
      this.onChosen(null);
    }
    return asks;
  }

  showItems(text, users, more) {
    users.forEach(({ head, email, base }) => {
      this.bases.set(head.toLowerCase(), base).set(email.toLowerCase(), base);
    });
    super.showItems(text, users, more);
  }

  accept(text, fullname) {
    super.accept(text, fullname);
    this.onChosen(text ? this.bases.get(text.toLowerCase()) ?? null : null);
  }
}
