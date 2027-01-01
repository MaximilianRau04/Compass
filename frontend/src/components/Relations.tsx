import { useState } from 'react'

import { type Correlation, useCorrelation, useCorrelations } from '../api/correlations'
import { useI18n } from '../i18n/context'
import type { MessageKey } from '../i18n/messages'
import { parseDate } from '../lib/format'
import { isClear } from '../lib/relations'
import { ScatterChart } from './charts'
import { SectionLabel } from './Layout'

const DAYS = 90
const SHOWN = 3

const metric = (name: string) => `corr.metric.${name}` as MessageKey

function Detail({ pair }: { pair: Correlation }) {
  const { t, locale } = useI18n()
  const result = useCorrelation(pair.x, pair.y, pair.lag, DAYS)
  if (result.isPending) return <p className="text-sm text-muted" role="status">{t('common.loading')}</p>
  if (result.isError) return <p className="text-sm text-signal" role="alert">{t('corr.loadError')}</p>
  const points = result.data.points.map((p) => ({
    key: p.date,
    x: p.x,
    y: p.y,
    label: parseDate(p.date).toLocaleDateString(locale, { day: 'numeric', month: 'short' }),
  }))
  return (
    <div className="pb-3">
      <ScatterChart points={points} xLabel={t(metric(pair.x))} yLabel={t(metric(pair.y))} format={(v) => v.toLocaleString(locale, { maximumFractionDigits: 1 })} />
      <p className="mt-1 font-mono text-2xs text-muted">
        {t('corr.days', { n: result.data.n })}
        {result.data.r !== null && ` · r = ${result.data.r.toLocaleString(locale)}`}
      </p>
    </div>
  )
}

/** The clearest relations between two daily values as sentences; a tap shows the days behind one. */
export function Relations() {
  const { t } = useI18n()
  const list = useCorrelations(DAYS)
  const [open, setOpen] = useState<string | null>(null)
  // The API sends the strongest first.
  const clear = (list.data ?? []).filter(isClear).slice(0, SHOWN)
  if (clear.length === 0) return null
  return (
    <section>
      <SectionLabel>{t('corr.title')}</SectionLabel>
      <ul className="divide-y divide-rule/60">
        {clear.map((c) => {
          const key = `${c.x}-${c.y}-${c.lag}`
          const effect = `corr.y.${c.y}.${c.r! > 0 ? 'up' : 'down'}` as MessageKey
          return (
            <li key={key}>
              <button type="button" aria-expanded={open === key} onClick={() => setOpen(open === key ? null : key)} className="flex w-full items-baseline justify-between gap-3 py-2.5 text-left hover:text-brass">
                <span>{t(c.lag > 0 ? 'corr.after' : 'corr.same', { x: t(`corr.x.${c.x}` as MessageKey), y: t(effect) })}</span>
                <span aria-hidden className="text-muted">{open === key ? '−' : '+'}</span>
              </button>
              {open === key && <Detail pair={c} />}
            </li>
          )
        })}
      </ul>
      <p className="mt-1 text-sm text-muted">{t('corr.hint', { n: DAYS })}</p>
    </section>
  )
}
