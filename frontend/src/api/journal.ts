import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api, put } from './client'

export interface JournalEntry {
  local_date: string
  /** 1 to 5 */
  mood: number | null
  /** 1 to 5 */
  energy: number | null
  text: string
  updated_at: string | null
}

export interface JournalWrite {
  mood?: number | null
  energy?: number | null
  text?: string | null
}

export function useJournalDay(day: string) {
  return useQuery({ queryKey: ['journal', 'day', day], queryFn: () => api<JournalEntry | null>(`/journal/${day}`) })
}

export function useSaveJournal() {
  const client = useQueryClient()
  return useMutation({
    // One after the other: two quick taps on a new day would both try to create its entry.
    scope: { id: 'journal' },
    // null: the day has no entry (nothing left in it).
    mutationFn: ({ day, data }: { day: string; data: JournalWrite }) => put<JournalEntry | null>(`/journal/${day}`, data),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ['habits'] })
      void client.invalidateQueries({ queryKey: ['correlations'] })
      void client.invalidateQueries({ queryKey: ['today'] })
      // Pending until the day is read again, so a tapped value does not flicker back.
      return client.invalidateQueries({ queryKey: ['journal'] })
    },
  })
}
