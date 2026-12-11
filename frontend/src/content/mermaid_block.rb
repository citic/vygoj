# Asciidoctor extension that content/document.py loads (asciidoctor -r) to convert statements and
# pages. It keeps the diagrams of the blocks with the mermaid style, as asciidoctor-diagram writes
# them:
#
#   [mermaid]
#   ----
#   include::img/design.mmd[]
#   ----
#
# Without the extension, Asciidoctor drops the unknown style and the block becomes a plain
# listing. With it, the block becomes a listing with the mermaid role, whose source the problem
# page and the pages draw in the browser (static/js/problem/diagrams.js):
# <div class="listingblock mermaid"><div class="content"><pre>source</pre></div></div>.
# Browsers without scripts, or a diagram that Mermaid cannot draw, show the source instead
require 'asciidoctor/extensions'

# Converts the listing and literal blocks with the mermaid style into listings with that role
class MermaidBlock < Asciidoctor::Extensions::BlockProcessor
  use_dsl
  named :mermaid
  on_contexts :listing, :literal
  parse_content_as :raw

  def process(parent, reader, attrs)
    role = [attrs['role'], 'mermaid'].compact.join(' ')
    # Only escape <, >, and &: the default substitutions of listings would also replace callouts
    # such as <1>, which are text of the diagram
    create_listing_block parent, reader.lines, attrs.merge('role' => role,
      'subs' => 'specialcharacters')
  end
end

Asciidoctor::Extensions.register do
  block MermaidBlock
end
