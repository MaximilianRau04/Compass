import * as Dialog from '@radix-ui/react-dialog'
import { useEffect, useState } from 'react'
import { toast } from 'sonner'

import { type JournalEntry, useJournalDay, useSaveJournal } from '../api/journal'
import { useI18n } from '../i18n/context'
import { addDays, longDate } from '../lib/format'
import { clearJournalDraft, loadJournalDraft, saveJournalDraft } from '../lib/journalDraft'
import { button, overlay } from '../lib/ui'

/** 1 to 5, saved with the tap; tapping the chosen value again clears it. */
function Scale({ day, name, entry }: { day: string; name: 'mood' | 'energy'; entry: JournalEntry | null }) {
  const { t } = useI18n()
  const save = useSaveJournal()
  // The tapped value shows at once; it gives way to the stored one when saving is done or failed.
  const value = save.isPending ? save.variables.data[name] : entry?.[name]
  return (
    <fieldset>
      <legend className="mb-1 block font-mono text-2xs tracking-wider text-muted uppercase">{t(`journal.${name}`)}</legend>
      <div className="flex gap-1.5">
        {[1, 2, 3, 4, 5].map((n) => (
          <button
            key={n}
            type="button"
            aria-pressed={value === n}
            aria-label={t('journal.scale', { n })}
            onClick={() => save.mutate({ day, data: { [name]: value === n ? null : n } }, { onError: (error) => toast.error(error.message) })}
            className={`grid h-9 w-9 place-items-center rounded-md border font-mono text-label ${value === n ? 'border-brass bg-brass/15 text-ink' : 'border-rule text-muted hover:border-ink hover:text-ink'}`}
          >
            {n}
          </button>
        ))}
      </div>
    </fieldset>
  )
}

function TextField({ day, saved }: { day: string; saved: string }) {
  const { t } = useI18n()
  const save = useSaveJournal()
  const [text, setText] = useState(() => loadJournalDraft(day, saved))
  const [draftStored, setDraftStored] = useState(true)
  const dirty = text !== saved
  useEffect(() => {
    if (!dirty || draftStored) return
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault() }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [dirty, draftStored])
  const change = (next: string) => {
    setText(next)
    if (next !== saved) setDraftStored(saveJournalDraft(day, next, saved))
    else {
      clearJournalDraft(day)
      setDraftStored(true)
    }
  }
  return (
    <form
      className="space-y-2"
      onSubmit={(e) => {
        e.preventDefault()
        // A promise instead of callbacks: with the new text saved, this field is already replaced.
        save.mutateAsync({ day, data: { text } }).then(
          () => {
            clearJournalDraft(day)
            setText(text.trim())
            toast(t('journal.saved'))
          },
          (error: Error) => toast.error(error.message),
        )
      }}
    >
      <textarea
        value={text}
        onChange={(e) => change(e.target.value)}
        readOnly={save.isPending}
        rows={text ? 4 : 2}
        maxLength={20000}
        aria-label={t('journal.text')}
        placeholder={t('journal.placeholder')}
        className="w-full rounded-md border border-rule bg-paper px-3 py-2 text-input focus:border-brass focus:outline-none"
      />
      {dirty && (
        <div className="flex items-center gap-3">
          <button type="submit" disabled={save.isPending} className={button('primary', 'sm')}>
            {t('journal.save')}
          </button>
          <span className="text-label text-muted">{t(draftStored ? 'journal.draftSaved' : 'journal.draftUnavailable')}</span>
        </div>
      )}
    </form>
  )
}

/** Mood, energy and an optional text of one day. */
export function JournalFields({ day }: { day: string }) {
  const { t } = useI18n()
  const { data: entry, error } = useJournalDay(day)
  if (entry === undefined) return <p className={`text-sm ${error ? 'text-signal' : 'text-muted'}`}>{error ? error.message : t('common.loading')}</p>
  const saved = entry?.text ?? ''
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-x-6 gap-y-3">
        <Scale key={`mood:${day}`} day={day} name="mood" entry={entry} />
        <Scale key={`energy:${day}`} day={day} name="energy" entry={entry} />
      </div>
      {/* Keyed by the saved text, so another day or a text written by the assistant starts fresh. */}
      <TextField key={`${day}:${saved}`} day={day} saved={saved} />
    </div>
  )
}

/** The entry of any day, opened from the search; the arrows go to the days around it. */
export function JournalSheet({ day, today, onDay, onClose }: { day: string | null; today: string; onDay: (day: string) => void; onClose: () => void }) {
  const { t, locale } = useI18n()
  return (
    <Dialog.Root open={day !== null} onOpenChange={(open) => !open && onClose()}>
      <Dialog.Portal>
        <Dialog.Overlay className={overlay} />
        <Dialog.Content
          className="fixed inset-x-0 bottom-0 z-50 max-h-[92dvh] overflow-y-auto rounded-t-2xl border border-rule bg-paper-raised p-5 pb-[max(1.25rem,env(safe-area-inset-bottom))] shadow-xl sm:inset-x-auto sm:top-1/2 sm:bottom-auto sm:left-1/2 sm:w-[32rem] sm:-translate-x-1/2 sm:-translate-y-1/2 sm:rounded-2xl"
          aria-describedby={undefined}
        >
          {day !== null && (
            <>
              <div className="mb-4 flex items-end justify-between gap-3">
                <Dialog.Title className="font-display text-2xl leading-tight font-semibold">
                  <span className="block font-mono text-xs font-normal text-muted">{longDate(day, locale).date}</span>
                  {longDate(day, locale).weekday}
                </Dialog.Title>
                <div className="flex gap-2">
                  <button type="button" onClick={() => onDay(addDays(day, -1))} className={button('secondary')} aria-label={t('journal.prev')}>
                    ←
                  </button>
                  <button type="button" disabled={day >= today} onClick={() => onDay(addDays(day, 1))} className={button('secondary')} aria-label={t('journal.next')}>
                    →
                  </button>
                </div>
              </div>
              <JournalFields day={day} />
              <div className="mt-4 flex justify-end">
                <Dialog.Close className={button('quiet')}>{t('sheet.close')}</Dialog.Close>
              </div>
            </>
          )}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}
