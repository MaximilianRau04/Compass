/**
 * Checklist lines in the notes of a task: "- [ ] rent a van" is open, "- [x] get boxes" is done.
 * The notes stay plain text, so AI assistants and the search read them as before.
 */
const ITEM = /^(\s*[-*] \[)([ xX])(\] ?)(.*?)(\r?)$/

export interface ChecklistItem {
  /** The index of its line in the notes. */
  line: number
  done: boolean
  text: string
}

export function checklist(notes: string | null): ChecklistItem[] {
  return (notes ?? '').split('\n').flatMap((text, line) => {
    const match = ITEM.exec(text)
    return match && match[4].trim() ? [{ line, done: match[2] !== ' ', text: match[4] }] : []
  })
}

/** The notes with the item on that line ticked, or unticked if it was done. */
export function toggled(notes: string, line: number): string {
  return notes
    .split('\n')
    .map((text, i) =>
      i === line ? text.replace(ITEM, (_, start, mark, end, rest, cr) => `${start}${mark === ' ' ? 'x' : ' '}${end}${rest}${cr}`) : text,
    )
    .join('\n')
}

function isItem(text: string): boolean {
  const match = ITEM.exec(text)
  return !!match && !!match[4].trim()
}

/** The notes without their checklist lines: the text the user writes freely. */
export function prose(notes: string): string {
  return notes.split('\n').filter((text) => !isItem(text)).join('\n')
}

/** The notes with that free text in place of the old one, the checklist lines kept on top. */
export function withProse(notes: string, text: string): string {
  const items = notes.split('\n').filter(isItem)
  return items.length ? [...items, ...(text ? [text] : [])].join('\n') : text
}

/** The notes with a new open item behind the last one, or on a new last line. */
export function withItem(notes: string, text: string): string {
  const lines = notes === '' ? [] : notes.split('\n')
  const last = lines.findLastIndex(isItem)
  lines.splice(last === -1 ? lines.length : last + 1, 0, `- [ ] ${text}`)
  return lines.join('\n')
}

/** The notes without the item on that line. */
export function withoutItem(notes: string, line: number): string {
  return notes.split('\n').filter((_, i) => i !== line).join('\n')
}

/**
 * `mine`, edited from `base`, with what was added at the end of the notes elsewhere meanwhile (an
 * assistant's add_task_note while the sheet is open). Null when they changed in another way.
 */
export function merged(base: string, mine: string, theirs: string): string | null {
  if (theirs === base) return mine
  const start = base.trimEnd()
  const added = theirs.slice(start.length)
  if (!theirs.startsWith(start) || (start && !added.startsWith('\n'))) return null
  return [mine.trimEnd(), added.trim()].filter(Boolean).join('\n\n')
}
