import type { Correlation } from '../api/correlations'

/** Whether a relation is worth a sentence: at least medium, and for its number of days too strong
 *  to be likely chance (r · √n ≥ 2, about 5 %): 0.63 with 10 days, 0.3 from 45 days on. */
export const isClear = ({ r, n }: Pick<Correlation, 'r' | 'n'>) => r !== null && Math.abs(r) >= 0.3 && Math.abs(r) * Math.sqrt(n) >= 2
