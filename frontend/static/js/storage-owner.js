// Deletes the data that the pages keep in this browser (localStorage) when it belongs to another
// user than the logged one, before any other script of the page reads it, so a user never gets the
// drafts, the settings, or anything else of the one who used the browser before, e.g. in a computer
// lab. The owner (data-storage-owner of <html>, storage_owner() of browser_storage.py) tells whose
// the data is without telling who they are. It is a classic script in the head of the pages of
// logged users (base.html), so it runs before their modules. Besides, the drafts of the solutions
// that another user finds in the browser are encrypted with a key of their owner
// (problem/drafts.js)
(() => {
  // Key of localStorage with the owner of its data
  const OWNER_KEY = 'owner';
  const owner = document.documentElement.dataset.storageOwner;
  try {
    if (owner && window.localStorage.getItem(OWNER_KEY) !== owner) {
      window.localStorage.clear();
      window.localStorage.setItem(OWNER_KEY, owner);
    }
  } catch (error) {
    // The browser may block localStorage, e.g. for this site, and then pages keep nothing there
    console.error(error);
  }
})();
