import { useState } from 'react'
import { toast } from 'sonner'

import { useToggleDone } from '../api/tasks'
import type { Task } from '../api/types'
import { useI18n } from '../i18n/context'
import { checklist } from '../lib/checklist'
import { AREA_BG, AREA_TEXT, isOverdue, recurrenceLabel, relativeDay, shortTime } from '../lib/format'

export const DRAG_TYPE = 'application/x-compass-task'

export function TaskItem({
  task,
  today,
  onOpen,
  draggable = false,
  onTag,
  children,
}: {
  task: Task
  today: string
  onOpen: (task: Task) => void
  /** Can be dragged onto a board column; the task id travels as DRAG_TYPE. */
  draggable?: boolean
  /** Makes the tags buttons, e.g. to filter the list by one. */
  onTag?: (tag: string) => void
  children?: React.ReactNode
}) {
  const toggle = useToggleDone()
  const { t, locale } = useI18n()
  const sourceLabel = { ilias: 'ILIAS', feed: t('source.feed'), email: t('source.email'), claude: t('source.ai'), manual: null }[task.source]
  // Shown at once on click, so the tick and the strike-through play before the list refetches.
  // It only counts while the task still has the status it was clicked in.
  const [click, setClick] = useState<{ from: Task['status']; done: boolean } | null>(null)
  const ticked = click && click.from === task.status ? click.done : null
  const done = ticked ?? task.status === 'done'
  const overdue = isOverdue(task, today)
  const steps = checklist(task.notes)
  const stepsDone = steps.filter((step) => step.done).length

  const onToggle = () => {
    setClick({ from: task.status, done: !done })
    toggle.mutate(task, {
      onSuccess: (updated) => {
        if (updated.status === 'done') {
          toast(t('task.completedToast', { title: task.title }), {
            action: { label: t('task.undo'), onClick: () => toggle.mutate(updated) },
          })
        }
      },
      onError: (error) => {
        setClick(null)
        toast.error(error.message)
      },
    })
  }

  return (
    <li
      className={['group flex items-start gap-3 py-2.5', draggable ? 'cursor-grab active:cursor-grabbing' : ''].join(' ')}
      draggable={draggable || undefined}
      onDragStart={
        draggable
          ? (e) => {
              e.dataTransfer.setData(DRAG_TYPE, String(task.id))
              e.dataTransfer.effectAllowed = 'move'
            }
          : undefined
      }
    >
      <button
        type="button"
        onClick={onToggle}
        disabled={toggle.isPending}
        aria-label={t(done ? 'task.reopen' : 'task.complete', { title: task.title })}
        className={[
          // The circle stays small; the invisible ::before makes the touch target 44 x 40 px.
          "relative mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-full border-[1.5px] transition-colors before:absolute before:-inset-x-3 before:-inset-y-2.5 before:content-['']",
          ticked ? 'pop' : '',
          done
            ? 'border-sea bg-sea text-paper'
            : task.priority === 'urgent'
              ? 'border-signal hover:bg-signal/10'
              : task.priority === 'high'
                ? 'border-brass hover:bg-brass/10'
                : 'border-muted/60 hover:border-ink',
        ].join(' ')}
      >
        {done && (
          <svg viewBox="0 0 12 12" className="h-3 w-3" aria-hidden>
            <path d="M2.5 6.2l2.3 2.3 4.7-5" pathLength={1} className={ticked ? 'draw' : ''} style={{ animationDuration: '320ms', animationDelay: '80ms' }} fill="none" stroke="currentColor" strokeWidth="1.8" />
          </svg>
        )}
      </button>

      <div className="min-w-0 flex-1">
      <button type="button" onClick={() => onOpen(task)} className="w-full text-left">
        <span className={['block leading-snug transition-colors duration-300', done ? 'text-muted' : ''].join(' ')}>
          <span className="strike" data-done={done}>
            {task.title}
          </span>
        </span>
        <span className="mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-0.5 font-mono text-2xs text-muted">
          {task.area && (
            <span className={`inline-flex items-center gap-1.5 ${AREA_TEXT[task.area.color] ?? ''}`}>
              <span className={`h-1.5 w-1.5 rounded-full ${AREA_BG[task.area.color] ?? 'bg-muted'}`} />
              {task.area.name}
            </span>
          )}
          {task.due_date && (
            <span className={overdue ? 'font-medium text-signal' : ''}>
              {t('task.due', { date: relativeDay(task.due_date, today, t, locale) })}
              {task.due_time && ` ${shortTime(task.due_time)}`}
            </span>
          )}
          {task.scheduled_date && task.scheduled_date !== today && (
            <span>@{relativeDay(task.scheduled_date, today, t, locale)}</span>
          )}
          {task.recurrence && <span>↻ {recurrenceLabel(task.recurrence, t, locale)}</span>}
          {steps.length > 0 && (
            <span aria-label={t('task.checklist', { done: stepsDone, total: steps.length })}>
              ✓ {stepsDone}/{steps.length}
            </span>
          )}
          {!onTag && task.tags.map((tag) => <span key={tag}>#{tag}</span>)}
          {sourceLabel && <span className="uppercase">{sourceLabel}</span>}
        </span>
      </button>
      {onTag && task.tags.length > 0 && (
        <span className="flex flex-wrap gap-x-3 font-mono text-2xs text-muted">
          {task.tags.map((tag) => (
            <button key={tag} type="button" onClick={() => onTag(tag)} aria-label={t('tasks.filterTag', { tag })} className="py-1 hover:text-brass hover:underline">
              #{tag}
            </button>
          ))}
        </span>
      )}
      {children}
      </div>
    </li>
  )
}
