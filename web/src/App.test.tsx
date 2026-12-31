import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import App from './App'

function apiAnswers(status: number, body: object) {
  vi.stubGlobal('fetch', async () => new Response(JSON.stringify(body), { status }))
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

it('shows the API and database as up', async () => {
  apiAnswers(200, { status: 'ok', version: '0.1.0', database: 'up' })

  render(<App />)

  expect(await screen.findByText('up (version 0.1.0)')).toBeTruthy()
  expect(screen.getByText('up')).toBeTruthy()
})

it('shows the database as down while the API still answers', async () => {
  apiAnswers(503, { status: 'degraded', version: '0.1.0', database: 'down' })

  render(<App />)

  expect(await screen.findByText('down')).toBeTruthy()
})

it('says how to start the API when it cannot be reached', async () => {
  vi.stubGlobal('fetch', async () => {
    throw new TypeError('fetch failed')
  })

  render(<App />)

  expect(await screen.findByText(/The API is not reachable/)).toBeTruthy()
})
