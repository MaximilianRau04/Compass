import * as Dialog from '@radix-ui/react-dialog'
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'
import { toast } from 'sonner'

import { useNotes } from '../api/notes'
import { fetchTask, useAreas, useTaskEvents, useTodayDate, useUpdateTask } from '../api/tasks'
import type { Task, TaskPriority, TaskStatus, TaskUpdate } from '../api/types'
import { useI18n } from '../i18n/context'
import { checklist, merged, prose, toggled, withItem, withoutItem, withProse } from '../lib/checklist'
import { recurrenceLabel } from '../lib/format'
import { button, overlay } from '../lib/ui'
import { ConfirmDialog } from './ConfirmDialog'
import { MoveTask } from './MoveTask'

const RECURRENCE_PRESETS = [
  '',
  'FREQ=DAILY',
  'FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR',
  'FREQ=WEEKLY',
  'FREQ=WEEKLY;INTERVAL=2',
  'FREQ=MONTHLY',
  'FREQ=YEARLY',
]

const STATUSES: TaskStatus[] = ['open', 'in_progress', 'done', 'cancelled']
const PRIORITIES: TaskPriority[] = ['low', 'normal', 'high', 'urgent']
const EVENT_TYPES = ['created', 'updated', 'synced', 'completed', 'reopened', 'cancelled', 'status_changed'] as const

type Draft = {
  title: string
  notes: string
  area_id: string
  tags: string
  priority: TaskPriority
  status: TaskStatus
  due_date: string
  due_time: string
  scheduled_date: string
  recurrence: string
}

function toDraft(task: Task): Draft {
  return {
    title: task.title,
    notes: task.notes ?? '',
    area_id: task.area_id ? String(task.area_id) : '',
    tags: task.tags.map((t) => `#${t}`).join(' '),
    priority: task.priority,
    status: task.status,
    due_date: task.due_date ?? '',
    due_time: task.due_time?.slice(0, 5) ?? '',
    scheduled_date: task.scheduled_date ?? '',
    recurrence: task.recurrence ?? '',
  }
}

function changes(task: Task, draft: Draft): TaskUpdate {
  const before = toDraft(task)
  const out: TaskUpdate = {}
  const orNull = (v: string) => (v === '' ? null : v)
  if (draft.title !== before.title) out.title = draft.title.trim()
  if (draft.notes !== before.notes) out.notes = orNull(draft.notes)
  if (draft.area_id !== before.area_id) out.area_id = draft.area_id ? Number(draft.area_id) : null
  if (draft.tags !== before.tags) out.tags = draft.tags.split(/[\s,]+/).filter(Boolean)
  if (draft.priority !== before.priority) out.priority = draft.priority
  if (draft.status !== before.status) out.status = draft.status
  if (draft.due_date !== before.due_date) out.due_date = orNull(draft.due_date)
  if (draft.due_time !== before.due_time) out.due_time = orNull(draft.due_time)
  if (draft.scheduled_date !== before.scheduled_date) out.scheduled_date = orNull(draft.scheduled_date)
  if (draft.recurrence !== before.recurrence) out.recurrence = orNull(draft.recurrence)
  return out
}

const field = 'w-full rounded-md border border-rule bg-paper px-3 py-2 text-input focus:border-brass focus:outline-none'
const label = 'mb-1 block font-display text-xs font-semibold tracking-[0.12em] text-muted uppercase'

export function TaskSheet({ task, onClose }: { task: Task | null; onClose: () => void }) {
  const { t } = useI18n()
  const [dirty, setDirty] = useState(false)
  const [confirm, setConfirm] = useState(false)
  const close = () => { if (dirty) setConfirm(true); else onClose() }
  return (
    <Dialog.Root open={task !== null} onOpenChange={(open) => !open && close()}>
      <Dialog.Portal>
        <Dialog.Overlay className={overlay} />
        <Dialog.Content
          className="fixed inset-x-0 bottom-0 z-50 max-h-[92dvh] overflow-y-auto rounded-t-2xl border border-rule bg-paper-raised p-5 pb-[max(1.25rem,env(safe-area-inset-bottom))] shadow-xl sm:inset-x-auto sm:top-1/2 sm:bottom-auto sm:left-1/2 sm:w-[34rem] sm:-translate-x-1/2 sm:-translate-y-1/2 sm:rounded-2xl"
          aria-describedby={undefined}
        >
          {task && <TaskForm key={task.id} task={task} onClose={onClose} onRequestClose={close} onDirtyChange={setDirty} />}
        </Dialog.Content>
      </Dialog.Portal>
      <ConfirmDialog open={confirm} onOpenChange={setConfirm} title={t('sheet.unsavedTitle')} description={t('sheet.unsavedText')} confirm={t('sheet.discardChanges')} onConfirm={() => { setDirty(false); onClose() }} />
    </Dialog.Root>
  )
}

function TaskForm({ task, onClose, onRequestClose, onDirtyChange }: { task: Task; onClose: () => void; onRequestClose: () => void; onDirtyChange: (dirty: boolean) => void }) {
  const { t, locale } = useI18n()
  const [draft, setDraft] = useState<Draft>(() => toDraft(task))
  const areas = useAreas()
  const events = useTaskEvents(task.id)
  const notes = useNotes({ taskId: task.id })
  const update = useUpdateTask()
  const today = useTodayDate()
  const set = <K extends keyof Draft>(key: K, value: Draft[K]) => setDraft((d) => ({ ...d, [key]: value }))
  // What the draft is compared against: the task when the sheet opened, plus what it saved since.
  // Not `task`: a refetch brings in changes made elsewhere, which would then look like own edits.
  const [saved, setSaved] = useState(task)
  const pending = changes(saved, draft)
  const dirty = Object.keys(pending).length > 0
  useEffect(() => { onDirtyChange(dirty) }, [dirty, onDirtyChange])
  const items = checklist(draft.notes)
  const [newItem, setNewItem] = useState('')
  // One save after the other: two quick ticks must not overtake each other.
  const queue = useRef<Promise<unknown>>(Promise.resolve())
  const savedNotes = useRef(task.notes ?? '')
  const persist = (data: TaskUpdate): Promise<unknown> => {
    const run = queue.current.then(async () => {
      if (data.notes === undefined) return update.mutateAsync({ id: task.id, data })
      const mine = data.notes ?? ''
      const notes = merged(savedNotes.current, mine, (await fetchTask(task.id)).notes ?? '')
      if (notes === null) throw new Error(t('sheet.notesChanged'))
      await update.mutateAsync({ id: task.id, data: { ...data, notes: notes || null } })
      savedNotes.current = mine
    })
    queue.current = run.catch(() => {})
    return run
  }
  // Ticking, adding and removing items saves at once when no other draft edits exist.
  const itemSaves = useRef(0)
  const setItems = (next: string) => {
    set('notes', next)
    if (dirty) return
    // Counts as saved right away, so the next tick saves too instead of waiting for the button.
    setSaved((s) => ({ ...s, notes: next || null }))
    itemSaves.current++
    void persist({ notes: next || null })
      .catch((error: Error) => toast.error(error.message))
      .finally(() => {
        itemSaves.current--
        if (itemSaves.current === 0) setSaved((s) => ({ ...s, notes: savedNotes.current || null }))
      })
  }
  const addItem = () => {
    if (!newItem.trim()) return
    setItems(withItem(draft.notes, newItem.trim()))
    setNewItem('')
  }

  const save = (data: TaskUpdate, message: string, undo?: TaskUpdate) =>
    void persist(data).then(
      () => {
        // Discarding is one tap; the toast can take it back.
        if (undo) toast(message, { action: { label: t('sheet.undo'), onClick: () => update.mutate({ id: task.id, data: undo }) } })
        else toast.success(message)
        onClose()
      },
      (error: Error) => toast.error(error.message),
    )

  const recurrenceOptions = RECURRENCE_PRESETS.includes(draft.recurrence)
    ? RECURRENCE_PRESETS
    : [...RECURRENCE_PRESETS, draft.recurrence]

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        if (dirty) save(pending, t('sheet.saved'))
        else onClose()
      }}
      className="space-y-4"
    >
      <Dialog.Title className="sr-only">{t('sheet.title')}</Dialog.Title>
      <textarea
        value={draft.title}
        onChange={(e) => set('title', e.target.value)}
        rows={2}
        required
        aria-label={t('sheet.titleField')}
        className="w-full resize-none rounded-md bg-transparent font-display text-2xl leading-tight font-semibold focus-visible:outline-none"
      />

      {(task.status === 'open' || task.status === 'in_progress') && (
        <div>
          <span className={label}>{t('move.title')}</span>
          {/* Moving saves at once, so it waits until the edits in the form are saved or undone. */}
          <MoveTask task={task} today={today} variant="pills" disabled={dirty} onMoved={onClose} />
        </div>
      )}

      <div className="grid grid-cols-2 gap-3">
        <div>
          <label className={label} htmlFor="due_date">
            {t('sheet.due')}
          </label>
          <input id="due_date" type="date" value={draft.due_date} onChange={(e) => set('due_date', e.target.value)} className={field} />
        </div>
        <div>
          <label className={label} htmlFor="due_time">
            {t('sheet.time')}
          </label>
          <input id="due_time" type="time" value={draft.due_time} onChange={(e) => set('due_time', e.target.value)} className={field} />
        </div>
        <div>
          <label className={label} htmlFor="scheduled_date">
            {t('sheet.scheduled')}
          </label>
          <input
            id="scheduled_date"
            type="date"
            value={draft.scheduled_date}
            onChange={(e) => set('scheduled_date', e.target.value)}
            className={field}
          />
        </div>
        <div>
          <label className={label} htmlFor="recurrence">
            {t('sheet.recurrence')}
          </label>
          <select id="recurrence" value={draft.recurrence} onChange={(e) => set('recurrence', e.target.value)} className={field}>
            {recurrenceOptions.map((rule) => (
              <option key={rule} value={rule}>
                {rule ? recurrenceLabel(rule, t, locale) : t('sheet.recurrenceNone')}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label className={label} htmlFor="area">
            {t('sheet.area')}
          </label>
          <select id="area" value={draft.area_id} onChange={(e) => set('area_id', e.target.value)} className={field}>
            <option value="">{t('sheet.areaNone')}</option>
            {areas.data?.map((area) => (
              <option key={area.id} value={area.id}>
                {area.name}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label className={label} htmlFor="priority">
            {t('sheet.priority')}
          </label>
          <select
            id="priority"
            value={draft.priority}
            onChange={(e) => set('priority', e.target.value as TaskPriority)}
            className={field}
          >
            {PRIORITIES.map((p) => (
              <option key={p} value={p}>
                {t(`priority.${p}`)}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label className={label} htmlFor="status">
            {t('sheet.status')}
          </label>
          <select id="status" value={draft.status} onChange={(e) => set('status', e.target.value as TaskStatus)} className={field}>
            {STATUSES.map((s) => (
              <option key={s} value={s}>
                {t(`status.${s}`)}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label className={label} htmlFor="tags">
            {t('sheet.tags')}
          </label>
          <input id="tags" value={draft.tags} onChange={(e) => set('tags', e.target.value)} placeholder={t('sheet.tagsPlaceholder')} className={field} />
        </div>
      </div>

      <div>
        <label className={label} htmlFor="notes">
          {t('sheet.notes')}
        </label>
        {/* The notes stay one text: "- [ ] rent a van" lines show here as the checklist, the rest in the field below. */}
        <ul className="mb-2" aria-label={t('sheet.checklist')}>
          {items.map((item) => (
            <li key={item.line} className="flex items-start gap-1">
              <label className="flex min-w-0 flex-1 cursor-pointer items-start gap-2.5 py-1.5">
                <input
                  type="checkbox"
                  checked={item.done}
                  onChange={() => setItems(toggled(draft.notes, item.line))}
                  className="mt-1 h-4 w-4 shrink-0 accent-brass"
                />
                <span className={['min-w-0 break-words leading-snug', item.done ? 'text-muted line-through' : ''].join(' ')}>{item.text}</span>
              </label>
              <button
                type="button"
                onClick={() => setItems(withoutItem(draft.notes, item.line))}
                aria-label={t('sheet.checklistRemove', { text: item.text })}
                className="px-2 py-1 text-muted hover:text-ink"
              >
                ×
              </button>
            </li>
          ))}
          <li className="flex items-center gap-2.5 py-1">
            <span aria-hidden className="h-4 w-4 shrink-0 rounded-sm border border-rule" />
            <input
              value={newItem}
              onChange={(e) => setNewItem(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  e.preventDefault()
                  addItem()
                }
              }}
              onBlur={addItem}
              placeholder={t('sheet.checklistAdd')}
              aria-label={t('sheet.checklistAdd')}
              enterKeyHint="done"
              className="min-w-0 flex-1 bg-transparent py-0.5 placeholder:text-muted focus:outline-none"
            />
          </li>
        </ul>
        <textarea id="notes" value={prose(draft.notes)} onChange={(e) => set('notes', withProse(draft.notes, e.target.value))} rows={3} maxLength={20_000} className={field} />
      </div>

      {notes.data && notes.data.length > 0 && (
        <div>
          <span className={label}>{t('notes.title')}</span>
          <ul className="space-y-0.5 text-sm">
            {notes.data.map((note) => (
              <li key={note.id}>
                <Link to={`/notes?id=${note.id}`} onClick={onClose} className="text-brass hover:underline">
                  {note.title}
                </Link>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="flex items-center gap-2 pt-1">
        {task.status === 'cancelled' ? (
          <button type="button" onClick={() => save({ status: 'open' }, t('sheet.restored'))} className={button('secondary')}>
            {t('sheet.restore')}
          </button>
        ) : (
          <button type="button" onClick={() => save({ status: 'cancelled' }, t('sheet.discarded'), { status: task.status })} className={button('danger')}>
            {t('sheet.discard')}
          </button>
        )}
        <span className="flex-1" />
        <button type="button" onClick={onRequestClose} className={button('quiet')}>{t('sheet.close')}</button>
        <button
          type="submit"
          disabled={!dirty || update.isPending || !draft.title.trim()}
          className={`${button('primary')} font-display font-semibold tracking-wide uppercase`}
        >
          {t('sheet.save')}
        </button>
      </div>

      {events.data && events.data.length > 0 && (
        <details className="border-t border-rule pt-3">
          <summary className={`${label} cursor-pointer`}>{t('sheet.history')}</summary>
          <ol className="mt-2 space-y-1 font-mono text-2xs text-muted">
            {events.data.map((event) => (
              <li key={event.id} className="flex gap-3">
                <time className="shrink-0">
                  {new Date(event.created_at).toLocaleString(locale, { dateStyle: 'short', timeStyle: 'short' })}
                </time>
                <span>
                  {(EVENT_TYPES as readonly string[]).includes(event.type)
                    ? t(`event.${event.type as (typeof EVENT_TYPES)[number]}`)
                    : event.type}
                  {(event.type === 'updated' || event.type === 'synced') && `: ${Object.keys(event.payload).join(', ')}`}
                  {event.actor !== 'web' && ` (${event.actor})`}
                </span>
              </li>
            ))}
          </ol>
        </details>
      )}
    </form>
  )
}
