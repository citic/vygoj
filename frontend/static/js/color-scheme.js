// The color scheme of the page: the one that the user chose, in the data-color-scheme attribute of
// <html>, or the one of the operating system without it, as the styles (site.css). For what the
// styles cannot color, e.g. the code editors and the diagrams, and for who changes it: the menu of
// the header and the preferences

const root = document.documentElement;
const systemDark = matchMedia('(prefers-color-scheme: dark)');

// Return the scheme that the user chose: light, dark, or default, the one of the system
export function chosenScheme() {
  return root.dataset.colorScheme ?? 'default';
}

// Return whether the page is dark now
export function isDark() {
  const scheme = chosenScheme();
  return scheme === 'default' ? systemDark.matches : scheme === 'dark';
}

// Show the page in a scheme: light, dark, or default. It does not save it
export function applyScheme(scheme) {
  if (scheme === 'default') {
    delete root.dataset.colorScheme;
  } else {
    root.dataset.colorScheme = scheme;
  }
}

// Call the listener after the user chooses a scheme, or the one of the system changes
export function onSchemeChange(listener) {
  systemDark.addEventListener('change', () => listener());
  new MutationObserver(() => listener())
    .observe(root, { attributes: true, attributeFilter: ['data-color-scheme'] });
}
