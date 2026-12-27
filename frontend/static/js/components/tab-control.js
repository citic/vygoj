// Tab control: a row of tabs and the panel of the selected one. Other elements may follow the tab
// list in that row, e.g. a toolbar:
//   <tab-control>
//     <div role="tablist" aria-label="Test cases"><button>1</button><button>2</button></div>
//     <div id="active_test" role="tabpanel">...</div>
//   </tab-control>
// The tabs share the panel: the page fills it when the tab control sends a change event, whose
// detail is the index of the selected tab. Or each tab has a panel of its own, the panels in the
// order of the tabs, and the tab control shows the one of the selected tab and hides the others,
// e.g. the lists of courses of the home page:
//   <tab-control>
//     <div role="tablist" aria-label="Courses"><button>Mine</button><button>Others</button></div>
//     <section id="enrolled" role="tabpanel">...</section>
//     <section id="available" role="tabpanel" hidden>...</section>
//   </tab-control>
// The change events of the fields inside it bubble to it too (e.g. the text area of an editor of
// the panel in Firefox), so listeners check that their target is the tab control. Arrows, Home,
// and End move between the tabs. The page may add or remove buttons of the tab list, and then
// calls update()
class TabControl extends HTMLElement {
  connectedCallback() {
    // A window of files moves in the page (problem.js) and keeps its listeners
    if (this.panels) {
      return;
    }
    // The panels, HTMLElement[]: one shared by the tabs, or one for each tab
    this.panels = [...this.querySelectorAll(':scope > [role="tabpanel"]')];
    this.update();
    // Panels of their own start with the tab that the server selected, or the first one
    if (this.panels.length > 1) {
      this.selectedIndex = Math.max(this.selectedIndex, 0);
    }
    // The list takes the clicks and keys of its tabs, also of the ones added later
    const list = this.querySelector(':scope > [role="tablist"]');
    list?.addEventListener('click', ({ target }) => {
      const index = this.tabs.indexOf(target.closest('[role="tab"]'));
      if (index >= 0) {
        this.select(index);
      }
    });
    list?.addEventListener('keydown', (event) => this.move(event));
  }

  // Finds the buttons of the tab list again, also after the page added or removed some (e.g. the
  // files of a solution or the test cases of the user), and makes them tabs of the panel
  update() {
    // The buttons of the tab list, HTMLButtonElement[]
    this.tabs = [...this.querySelectorAll(':scope > [role="tablist"] > button')];
    this.tabs.forEach((tab, index) => {
      const panel = this.panelOf(index);
      tab.role = 'tab';
      tab.id = this.panels.length > 1 ? `${panel.id}_tab` : `${panel.id}_tab_${index + 1}`;
      tab.setAttribute('aria-controls', panel.id);
    });
  }

  // The panel of the tab at the index, HTMLElement: its own panel, or the shared one
  panelOf(index) {
    return this.panels.length > 1 ? this.panels[index] : this.panels[0];
  }

  // Index of the selected tab, or -1 if none is selected
  get selectedIndex() {
    return this.tabs.findIndex((tab) => tab.ariaSelected === 'true');
  }

  // Selects the tab at the index without telling the page, and shows its panel if it has one of
  // its own. Only the selected tab is in the order of the Tab key, and the arrows move between
  // the others
  set selectedIndex(index) {
    this.tabs.forEach((tab, position) => {
      tab.ariaSelected = String(position === index);
      tab.tabIndex = position === index ? 0 : -1;
    });
    if (this.panels.length > 1) {
      this.panels.forEach((panel, position) => { panel.hidden = position !== index; });
    }
    this.panelOf(index).setAttribute('aria-labelledby', this.tabs[index].id);
    // A long tab list scrolls itself to show the selected tab in its middle, without scrolling
    // the page as scrollIntoView() would
    const list = this.tabs[index].parentElement;
    const { top, height } = this.tabs[index].getBoundingClientRect();
    list.scrollTop += top - list.getBoundingClientRect().top - (list.clientHeight - height) / 2;
  }

  // Selects the tab of the panel of the given id without telling the page, e.g. the one of the
  // fragment of the URL, and returns whether the tab control has it
  selectPanel(id) {
    const index = this.panels.findIndex((panel) => panel.id === id);
    if (index >= 0) {
      this.selectedIndex = index;
    }
    return index >= 0;
  }

  // Selects the tab of the element of the given id, a panel or something inside it, e.g. the one of
  // the fragment of the URL, without telling the page. The browser could not scroll to an element
  // inside a hidden panel, so this does it
  showTarget(id) {
    const target = document.getElementById(id);
    const panel = this.panels.find((candidate) => candidate.contains(target));
    if (panel) {
      this.selectPanel(panel.id);
      if (panel !== target) {
        target.scrollIntoView();
      }
    }
  }

  // Keeps the selected tab in the fragment of the URL: selects the one of its element, now and when
  // the fragment changes, and writes there the one that the user chooses, so a reload shows it
  followFragment() {
    const show = () => this.showTarget(window.location.hash.slice(1));
    show();
    window.addEventListener('hashchange', show);
    this.addEventListener('change', ({ target }) => {
      // The change events of the fields of the panels bubble to the tab control too
      if (target === this) {
        window.history.replaceState(null, '', `#${this.panelOf(this.selectedIndex).id}`);
      }
    });
  }

  // Selects the tab at the index and tells the page with a change event
  select(index) {
    this.selectedIndex = index;
    this.dispatchEvent(new CustomEvent('change', { detail: index }));
  }

  // The arrows select the tab before or after the selected one, going around at the ends, and
  // Home and End select the first or the last tab
  move(event) {
    const { length } = this.tabs;
    const index = {
      ArrowLeft: this.selectedIndex - 1,
      ArrowRight: this.selectedIndex + 1,
      Home: 0,
      End: length - 1,
    }[event.key];
    if (index !== undefined) {
      event.preventDefault();
      this.select((index + length) % length);
      this.tabs[this.selectedIndex].focus();
    }
  }
}

customElements.define('tab-control', TabControl);
