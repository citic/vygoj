# Asciidoctor extension that pages/page_loader.py loads (asciidoctor -r) to convert pages. It takes
# the banks of questions out of the page, sidebars with the questions style:
#
#   [questions%shuffle,choose=2,points=2,attempts=3]
#   ****
#   [[cursor_count]]
#   How many cursors may a file have at most?
#
#   - ( ) One
#   - (x) Two
#
#   [feedback]
#   A file has a cursor for reading and another for writing.
#
#   [[write_cursor]]
#   After writing `hello`, the cursor is at number:[5], and text:[rewind,similarity=80%] moves it
#   to the start.
#   ****
#
# A question starts at a block with an id ([[id]] or [#id]) and goes to the next one; the blocks
# before the first question introduce the bank. A list whose items start with ( ) or (x) is a single
# choice, and blocks with the feedback style explain the question, or the option they are attached
# to (+). The inline macros number:[...] and text:[...] in the other blocks of a question are
# fields, which students fill in. The extension only reads the structure: page_loader.py checks
# it, so the mistakes of the professor become warnings that only they see.
#
# Each bank becomes a line with a random token and its number in the HTML, e.g.
# 3f2a...-bank-0, which the page replaces with the questions drawn for each student, and each
# field a mark with the token and its number in its block, e.g. 3f2a...-field-0, which the page
# replaces with an input. The output starts with the questions in JSON between two lines with the
# token, and the fields elsewhere, which are removed, are counted (stray_fields):
#
#   <token>
#   {"banks":[...],"nested":0,"stray_fields":0}
#   <token>
#   <HTML of the page>
#
# The token is new in each conversion, so the text of a page cannot forge it. The answer keys are
# in the JSON, which only the server reads.
require 'json'
require 'securerandom'
require 'asciidoctor/extensions'

# Marks of the options of a single choice at the start of a list item: ( ) or (x)
CHOICE_MARK = /\A\(([ xX])\)[ \t]*/

# Takes the banks of questions out of the document and keeps them in the document for
# QuestionsOutput. Banks are found also inside tables and other blocks
class QuestionsTree < Asciidoctor::Extensions::Treeprocessor
  BANKS = { context: :sidebar, style: 'questions', traverse_documents: true }.freeze

  def process(document)
    token = SecureRandom.hex(16)
    document.instance_variable_set(:@vygoj_token, token)
    found = document.find_by(BANKS)
    # A bank inside another one would show its answers in a question of the outer one
    nested = found.flat_map { |bank| bank.find_by(BANKS) - [bank] }.uniq
    nested.each { |bank| bank.parent.blocks.delete(bank) }
    banks = (found - nested).each_with_index.map do |bank, index|
      data = read_bank(bank)
      blocks = bank.parent.blocks
      blocks[blocks.index(bank)] = create_block(bank.parent, :pass, "#{token}-bank-#{index}", {})
      data
    end
    document.instance_variable_set(:@vygoj_questions,
      { 'token' => token, 'banks' => banks, 'nested' => nested.size })
    nil
  end

  private

  def read_bank(sidebar)
    attributes = %w[choose points attempts].to_h { |name| [name, sidebar.attr(name)] }
    bank = { 'title' => sidebar.title? ? sidebar.title : '', 'attributes' => attributes,
      'shuffle' => sidebar.option?('shuffle'), 'hide_answers' => sidebar.option?('hide_answers'),
      'intro' => '', 'questions' => [] }
    sidebar.blocks.each do |block|
      if block.id
        bank['questions'] << { 'id' => block.id, 'points' => block.attr('points'), 'parts' => [],
          'feedback' => '' }
      end
      question = bank['questions'].last
      if question.nil?
        bank['intro'] += block.convert
      elsif block.style == 'feedback'
        question['feedback'] += block.convert
      elsif block.context == :ulist && block.items.any? { |item| CHOICE_MARK.match?(raw(item)) }
        question['parts'] << read_choice(block)
      else
        question['parts'] << read_text(block)
      end
    end
    bank
  end

  # The HTML of a block of the text of a question, and the fields in it (FieldMacro), in order
  def read_text(block)
    document = block.document
    fields = []
    document.instance_variable_set(:@vygoj_fields, fields)
    { 'html' => block.convert, 'fields' => fields }
  ensure
    document.instance_variable_set(:@vygoj_fields, nil)
  end

  # The options of a single choice: their mark (x, a space, or nil without it), their text, the
  # blocks attached to them, and the feedback among those blocks
  def read_choice(list)
    options = list.items.map do |item|
      mark = CHOICE_MARK.match(raw(item))
      item.text = raw(item)[mark.end(0)..] if mark
      feedback = item.blocks.select { |block| block.style == 'feedback' }
      { 'mark' => mark && mark[1].downcase, 'html' => item.text,
        'blocks' => (item.blocks - feedback).map(&:convert).join("\n"),
        'feedback' => feedback.map(&:convert).join("\n") }
    end
    { 'choice' => options, 'name' => list.attr('name') }
  end

  # The source of the text of a list item, before its substitutions
  def raw(item)
    item.instance_variable_get(:@text) || ''
  end
end

# Fields of the text of a question, number:[4:5,8,name=after] and text:[rewind,fseek] (registered
# with both names): their values, the numbers or texts that they accept, and their named
# attributes, e.g. name, similarity, or case_sensitive-option of opts=case_sensitive. A field
# becomes a mark of the token and its number in its block. Anywhere else, e.g. in the options or
# the explanations of a question, or out of the banks, it is removed and counted. Asciidoctor
# substitutes the attributes as the text of their block, e.g. -> becomes &#8594;, but texts between
# + signs keep their characters, so their passthroughs are restored (fields.py reads them back)
class FieldMacro < Asciidoctor::Extensions::InlineMacroProcessor
  use_dsl
  format :short
  parse_content_as :attributes

  def process(parent, _target, attributes)
    document = parent.document
    fields = document.instance_variable_get(:@vygoj_fields)
    unless fields
      stray = document.instance_variable_get(:@vygoj_stray_fields) || 0
      document.instance_variable_set(:@vygoj_stray_fields, stray + 1)
      return create_inline(parent, :quoted, '')
    end
    positional, named = attributes.partition { |key, _| key.is_a?(Integer) }
    fields << { 'kind' => name.to_s,
      'values' => positional.sort.map { |_, value| restore(parent, value) },
      'attributes' => named.to_h { |key, value| [key.to_s, restore(parent, value)] } }
    token = document.instance_variable_get(:@vygoj_token)
    create_inline(parent, :quoted, "#{token}-field-#{fields.size - 1}")
  end

  private

  # The value with the texts of its passthroughs (+...+), which asciidoctor restores after the
  # macros. restore_passthroughs is not public in Asciidoctor 2
  def restore(parent, value)
    parent.send(:restore_passthroughs, value.to_s)
  end
end

# Writes the questions of the document before its HTML, between two lines with the token
class QuestionsOutput < Asciidoctor::Extensions::Postprocessor
  def process(document, output)
    data = document.instance_variable_get(:@vygoj_questions)
    return output unless data
    json = JSON.generate({ 'banks' => data['banks'], 'nested' => data['nested'],
      'stray_fields' => document.instance_variable_get(:@vygoj_stray_fields) || 0 })
    "#{data['token']}\n#{json}\n#{data['token']}\n#{output}"
  end
end

Asciidoctor::Extensions.register do
  tree_processor QuestionsTree
  inline_macro FieldMacro, :number
  inline_macro FieldMacro, :text
  postprocessor QuestionsOutput
end
