import { describe, expect, it } from 'vitest'

import { checklist, merged, prose, toggled, withItem, withoutItem, withProse } from './checklist'

const NOTES = ['Before the weekend:', '- [x] get boxes', '- [ ] rent a van', '  * [X] indented\r', '- [ ]', '-[ ] no item', '- [] neither', 'The end'].join('\n')

describe('checklist', () => {
  it('finds the items with their lines and leaves other text alone', () => {
    expect(checklist(NOTES)).toEqual([
      { line: 1, done: true, text: 'get boxes' },
      { line: 2, done: false, text: 'rent a van' },
      { line: 3, done: true, text: 'indented' },
    ])
    expect(checklist(null)).toEqual([])
    expect(checklist('just a note')).toEqual([])
  })
})

describe('toggled', () => {
  it('ticks and unticks one line and keeps the rest of the text', () => {
    expect(toggled(NOTES, 2).split('\n')[2]).toBe('- [x] rent a van')
    expect(toggled(NOTES, 1).split('\n')[1]).toBe('- [ ] get boxes')
    expect(toggled(NOTES, 3).split('\n')[3]).toBe('  * [ ] indented\r')
    expect(toggled(toggled(NOTES, 2), 2)).toBe(NOTES)
  })

  it('does nothing on a line that is not an item', () => {
    expect(toggled(NOTES, 0)).toBe(NOTES)
    expect(toggled(NOTES, 99)).toBe(NOTES)
  })
})

describe('prose and withProse', () => {
  it('splits the free text from the items and puts it back without losing either', () => {
    expect(prose(NOTES)).toBe(['Before the weekend:', '- [ ]', '-[ ] no item', '- [] neither', 'The end'].join('\n'))
    const edited = withProse(NOTES, 'new text\n')
    expect(checklist(edited).map((i) => i.text)).toEqual(['get boxes', 'rent a van', 'indented'])
    expect(prose(edited)).toBe('new text\n')
    expect(withProse('- [ ] a', '')).toBe('- [ ] a')
    expect(withProse('old', 'new')).toBe('new')
  })
})

describe('withItem and withoutItem', () => {
  it('adds behind the last item, or at the end without items', () => {
    expect(withItem('', 'x')).toBe('- [ ] x')
    expect(withItem('a', 'x')).toBe('a\n- [ ] x')
    expect(withItem('- [ ] a\ntext', 'x')).toBe('- [ ] a\n- [ ] x\ntext')
  })

  it('removes only that line', () => {
    expect(withoutItem(NOTES, 2)).toBe(NOTES.replace('- [ ] rent a van\n', ''))
  })
})

describe('merged', () => {
  it('keeps a paragraph added elsewhere and gives up on other changes', () => {
    expect(merged('- [ ] a', '- [x] a', '- [ ] a')).toBe('- [x] a')
    expect(merged('- [ ] a\n', '- [x] a\n', '- [ ] a\n\n2026-12-22: half done')).toBe('- [x] a\n\n2026-12-22: half done')
    expect(merged('', '- [ ] a', '2026-12-22: started')).toBe('- [ ] a\n\n2026-12-22: started')
    expect(merged('- [ ] a', '- [x] a', '- [ ] b')).toBeNull()
    expect(merged('ab', 'x', 'abc')).toBeNull()
  })
})
