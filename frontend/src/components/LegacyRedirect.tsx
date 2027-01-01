import { Navigate, useLocation, useSearchParams } from 'react-router'

/** Sends an old path to its new one, keeping the query (e.g. the bank's ?code=…) and hash. */
export function LegacyRedirect({ to }: { to: string }) {
  const { search, hash } = useLocation()
  return <Navigate to={`/${to}${search}${hash}`} replace />
}

/** /journal?day=… (the search, the app shortcut) opens the entry over Today, without a day today's. */
export function JournalRedirect() {
  const [params] = useSearchParams()
  return <Navigate to={`/?journal=${params.get('day') ?? 'today'}`} replace />
}
