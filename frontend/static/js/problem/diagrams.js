// Draws the Mermaid diagrams of the statement of a problem or the content of a page (.statement).
// Asciidoctor marks the [mermaid] blocks as <div class="listingblock mermaid"> with the source in
// a <pre> (src/content/mermaid_block.rb), and HTML may write <pre class="mermaid">. Mermaid is
// large, so it is imported only by the pages whose statement has diagrams. A diagram that Mermaid
// cannot draw keeps its source

// Pin the major version, so compatible updates arrive and breaking ones do not
const MERMAID_URL = 'https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs';

async function drawDiagrams() {
  const nodes = [...document.querySelectorAll('.statement .mermaid pre, .statement pre.mermaid')];
  if (nodes.length === 0) {
    return;
  }
  const sources = nodes.map((node) => node.textContent);
  const { default: mermaid } = await import(MERMAID_URL);
  mermaid.initialize({
    startOnLoad: false,
    // Statements come from course repos, which are untrusted: the strict level sanitizes the
    // HTML of the labels with DOMPurify and disables the clicks of the nodes (callbacks and
    // links). Directives of the diagrams (%%{init: ...}%%) cannot change it. The CSP of the page
    // is the second barrier: no inline scripts, and images only of this site
    securityLevel: 'strict',
    // Keep the source of a wrong diagram instead of the error image of Mermaid
    suppressErrorRendering: true,
    // Follow the color scheme of the site (color-scheme: light dark in site.css)
    theme: matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'default',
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

drawDiagrams().catch((error) => console.warn('The diagrams of the statement failed:', error));
