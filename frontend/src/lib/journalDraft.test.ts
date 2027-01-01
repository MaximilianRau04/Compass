import { beforeEach, describe, expect, it, vi } from 'vitest'

import { clearJournalDraft, loadJournalDraft, saveJournalDraft } from './journalDraft'

const items = new Map<string, string>()

beforeEach(() => {
  items.clear()
  vi.stubGlobal('window', { localStorage: {
    getItem: (key: string) => items.get(key) ?? null,
    setItem: (key: string, value: string) => { items.set(key, value) },
    removeItem: (key: string) => { items.delete(key) },
  } })
})

describe('journal drafts', () => {
  it('keeps drafts separate by day and clears them after saving', () => {
    saveJournalDraft('2026-11-18', 'Unsaved', 'A good day')
    expect(loadJournalDraft('2026-11-18', 'A good day')).toBe('Unsaved')
    expect(loadJournalDraft('2026-11-17', '')).toBe('')
    clearJournalDraft('2026-11-18')
    expect(loadJournalDraft('2026-11-18', 'A good day')).toBe('A good day')
  })

  it('does not restore an old draft over a newer saved text', () => {
    saveJournalDraft('2026-11-18', 'Old draft', 'A good day')
    expect(loadJournalDraft('2026-11-18', 'Written by the assistant')).toBe('Written by the assistant')
    expect(items.size).toBe(0)
  })

  it('ignores invalid or unavailable storage', () => {
    items.set('compass.journalDraft.2026-11-18', '{bad json')
    expect(loadJournalDraft('2026-11-18', 'Saved')).toBe('Saved')
    vi.stubGlobal('window', { get localStorage() { throw new Error('blocked') } })
    expect(loadJournalDraft('2026-11-18', 'Saved')).toBe('Saved')
    expect(saveJournalDraft('2026-11-18', 'x', 'Saved')).toBe(false)
  })
})
