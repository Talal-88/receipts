export type Health = {
  status: 'ok' | 'degraded'
  version: string
  database: 'up' | 'down'
}

export async function fetchHealth(signal?: AbortSignal): Promise<Health> {
  const response = await fetch('/api/health', { signal })
  // The API answers 503 with the same body when the database is down.
  if (!response.ok && response.status !== 503) {
    throw new Error(`Health check failed with status ${response.status}`)
  }
  return (await response.json()) as Health
}
