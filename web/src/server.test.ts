// @vitest-environment node
import { createServer } from 'vite'
import { expect, it } from 'vitest'

import config from '../vite.config'

it('gives pages from other ports of this computer no permission to read', async () => {
  const server = await createServer({ ...config, configFile: false, optimizeDeps: { noDiscovery: true } })
  await server.listen(0)

  const answer = await fetch(server.resolvedUrls!.local[0], { headers: { Origin: 'http://localhost:3000' } })

  expect(answer.status).toBe(200)
  expect(answer.headers.get('Access-Control-Allow-Origin')).toBeNull()
  await server.close()
})
