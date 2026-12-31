import { useEffect, useState } from 'react'

import { fetchHealth, type Health } from './api'

const REFRESH_MS = 5000

type Status = Health | 'checking' | 'unreachable'

function useHealth(): Status {
  const [status, setStatus] = useState<Status>('checking')

  useEffect(() => {
    const controller = new AbortController()
    const check = () =>
      fetchHealth(controller.signal)
        .then(setStatus)
        .catch(() => {
          if (!controller.signal.aborted) setStatus('unreachable')
        })

    check()
    const timer = setInterval(check, REFRESH_MS)
    return () => {
      controller.abort()
      clearInterval(timer)
    }
  }, [])

  return status
}

export default function App() {
  const status = useHealth()

  return (
    <>
      <header>
        <h1>Receipts</h1>
        <p>The back office of a made-up shop, where every task shows what it changed.</p>
      </header>
      <main>
        <section aria-labelledby="system-heading">
          <h2 id="system-heading">System</h2>
          <div role="status">
            <SystemStatus status={status} />
          </div>
        </section>
      </main>
    </>
  )
}

function SystemStatus({ status }: { status: Status }) {
  if (status === 'checking') {
    return <p>Checking the API...</p>
  }
  if (status === 'unreachable') {
    return (
      <p>
        The API is not reachable. Start it with <code>uv run python -m receipts</code>.
      </p>
    )
  }
  return (
    <dl>
      <dt>API</dt>
      <dd data-state="up">up (version {status.version})</dd>
      <dt>Database</dt>
      <dd data-state={status.database}>{status.database}</dd>
    </dl>
  )
}
