// What stands for the words that a short name leaves out
const ELLIPSIS = '…';

// The names of the courses in the boxes of a curriculum (curriculum-grid.js), which have the same
// height. The ones that do not fit lose words of their middle, e.g. Seminario…Nacional I, because
// the last ones tell apart the courses that follow others. The styles cannot do it: they only cut
// the end. The title of the box has the whole name, and so has the list of the narrow pages
export default class CourseNames {
  // The whole name of each element, WeakMap<HTMLElement, string>
  names = new WeakMap();

  // Fits the names again when the room that they have changes, also when they show, e.g. in a tab.
  // It waits for the next frame, because a name of the narrow pages changes its own height
  observer = new ResizeObserver((entries) => window.requestAnimationFrame(() => {
    entries.forEach(({ target }) => this.fit(target));
  }));

  // Fits the names in the boxes that the section has now, HTMLElement
  setup(section) {
    const elements = [...section.querySelectorAll('.box > .course_name')];
    this.observer.disconnect();
    elements.forEach((element) => {
      if (!this.names.has(element)) {
        this.names.set(element, element.textContent);
      }
      // It also calls the function now
      this.observer.observe(element);
    });
    // The letters have other widths once their font loads
    document.fonts.ready.then(() => elements.forEach((element) => this.fit(element)));
  }

  // Shows the whole name, or else the longest short one that fits in the element, which keeps its
  // last word unless only that word is already too long
  fit(element) {
    const fits = (text) => {
      element.textContent = text;
      return element.scrollHeight <= element.clientHeight + 1;
    };
    const name = this.names.get(element);
    // A hidden element has no height, and fits its name when it shows
    if (fits(name) || !element.clientHeight) {
      return;
    }
    const words = name.split(/\s+/).filter(Boolean);
    let shortNames = CourseNames.shorten(words);
    if (words.length === 1 || !fits(shortNames[0])) {
      shortNames = CourseNames.beginnings(name).map((text) => `${text}${ELLIPSIS}`);
    }
    let [best, end] = [0, shortNames.length];
    while (end - best > 1) {
      const middle = Math.floor((best + end) / 2);
      if (fits(shortNames[middle])) {
        best = middle;
      } else {
        end = middle;
      }
    }
    element.textContent = shortNames[best];
  }

  // Returns the names that leave out some words of the middle, from the shortest one to the longest
  // one, string[], with about as many letters before the ellipsis as after it. The first ones only
  // have some letters of the first word, for the narrowest boxes
  static shorten(words) {
    let [start, end] = [words[0], words.at(-1)];
    const shortNames = CourseNames.beginnings(start).map((text) => `${text}${ELLIPSIS}${end}`);
    for (let [first, last] = [1, words.length - 1]; first < last;) {
      shortNames.push(`${start}${ELLIPSIS}${end}`);
      if (start.length <= end.length) {
        start = `${start} ${words[first]}`;
        first += 1;
      } else {
        last -= 1;
        end = `${words[last]} ${end}`;
      }
    }
    return shortNames;
  }

  // Returns the first letter of the text, the first two, and so on without the whole text, string[]
  static beginnings(text) {
    const letters = [...text];
    return letters.slice(0, Math.max(letters.length - 1, 1))
      .map((_, index) => letters.slice(0, index + 1).join('').trimEnd());
  }
}
