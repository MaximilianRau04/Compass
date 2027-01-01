import { expect, it } from 'vitest'

import { de, en } from '../i18n/messages'
import { isClear } from './relations'

it('leaves out weak relations and those that rest on too few days', () => {
  expect(isClear({ r: null, n: 5 })).toBe(false)
  expect(isClear({ r: 0.5, n: 10 })).toBe(false)
  expect(isClear({ r: -0.7, n: 10 })).toBe(true)
  expect(isClear({ r: 0.25, n: 90 })).toBe(false)
  expect(isClear({ r: -0.35, n: 90 })).toBe(true)
})

// The pairs of PRESETS in backend/app/services/correlations.py.
it('has the words for every pair', () => {
  for (const texts of [de, en]) {
    for (const x of ['sleep', 'volume', 'steps', 'kcal', 'protein', 'energy']) expect(texts).toHaveProperty([`corr.x.${x}`])
    for (const y of ['mood', 'energy', 'resting_hr', 'sleep', 'weight', 'tasks_done'])
      for (const way of ['up', 'down']) expect(texts).toHaveProperty([`corr.y.${y}.${way}`])
  }
})
