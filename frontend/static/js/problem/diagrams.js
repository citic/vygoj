// Draws the Mermaid diagrams of the statement of a problem or the content of a page (.statement).
// Asciidoctor marks the [mermaid] blocks as <div class="listingblock mermaid"> with the source in
// a <pre> (src/content/mermaid_block.rb), and HTML may write <pre class="mermaid">. Mermaid is
// large, so it is imported only by the pages whose statement has diagrams. A diagram that Mermaid
// cannot draw keeps its source
import { isDark, onSchemeChange } from '../color-scheme.js';

// Pin the major version, so compatible updates arrive and breaking ones do not
const MERMAID_URL = 'https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs';

const nodes = [...document.querySelectorAll('.statement .mermaid pre, .statement pre.mermaid')];
// The drawings replace the sources in the nodes, and a change of the color scheme needs them again
const sources = nodes.map((node) => node.textContent);

// Draw the diagrams in the color scheme of the page
async function drawDiagrams(dark) {
  const { default: mermaid } = await import(MERMAID_URL);
  nodes.forEach((node, index) => {
    Object.assign(node, { textContent: sources[index] });
    // Mermaid skips the nodes that it already drew
    node.removeAttribute('data-processed');
  });
  mermaid.initialize({
    startOnLoad: false,
    // Statements come from course repos, which are untrusted: the strict level sanitizes the
    // HTML of the labels with DOMPurify and disables the clicks of the nodes (callbacks and
    // links). Directives of the diagrams (%%{init: ...}%%) cannot change it. The CSP of the page
    // is the second barrier: no inline scripts, and images only of this site
    securityLevel: 'strict',
    // Keep the source of a wrong diagram instead of the error image of Mermaid
    suppressErrorRendering: true,
    theme: dark ? 'dark' : 'default',
  });
  try {
    await mermaid.run({ nodes });
  } finally {
    // Mermaid empties the nodes of the diagrams that it could not draw, so their source is shown
    // again, as text
    nodes.forEach((node, index) => {
      if (!node.querySelector('svg')) {
        Object.assign(node, { textContent: sources[index] });
      }
    });
  }
}

// Whether the diagrams were drawn for the dark scheme, null before the first time
let drawnDark = null;
// True while the diagrams are being drawn
let drawing = false;

// Draw the diagrams, and again if the color scheme changes, also while they are being drawn
async function followScheme() {
  if (drawing) {
    return;
  }
  drawing = true;
  while (drawnDark !== isDark()) {
    drawnDark = isDark();
    try {
      // eslint-disable-next-line no-await-in-loop -- two drawings at once would mix their nodes
      await drawDiagrams(drawnDark);
    } catch (error) {
      console.warn('The diagrams of the statement failed:', error);
    }
  }
  drawing = false;
}

if (nodes.length > 0) {
  onSchemeChange(followScheme);
  followScheme();
}
