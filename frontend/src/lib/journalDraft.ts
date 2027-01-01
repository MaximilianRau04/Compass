const key = (day: string) => `compass.journalDraft.${day}`

function storage(): Storage | null {
  try {
    return window.localStorage
  } catch {
    return null
  }
}

export function clearJournalDraft(day: string) {
  try { storage()?.removeItem(key(day)) } catch { /* Storage may be full or disabled. */ }
}

/** Keeps an unsaved text on this device. `saved` is the stored text it started from. */
export function saveJournalDraft(day: string, text: string, saved: string): boolean {
  try {
    const store = storage()
    if (!store) return false
    store.setItem(key(day), JSON.stringify({ text, saved }))
    return true
  } catch { return false }
}

/** The unsaved text of the day, or the saved one. A draft of an older saved text is dropped. */
export function loadJournalDraft(day: string, saved: string): string {
  try {
    const raw = storage()?.getItem(key(day))
    if (!raw) return saved
    const draft: unknown = JSON.parse(raw)
    if (typeof draft !== 'object' || draft === null || !('saved' in draft) || draft.saved !== saved
      || !('text' in draft) || typeof draft.text !== 'string' || draft.text.length > 20000) {
      clearJournalDraft(day)
      return saved
    }
    return draft.text
  } catch {
    return saved
  }
}
