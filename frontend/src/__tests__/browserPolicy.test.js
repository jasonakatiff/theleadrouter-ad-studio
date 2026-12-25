import { readFileSync } from 'node:fs'
import { expect, test } from 'vitest'
import { browserPolicy } from '../../browserPolicy.js'

test('the app applies its script policy before loading any script', () => {
  const html = readFileSync('index.html', 'utf8')
  const doc = new DOMParser().parseFromString(html, 'text/html')
  const policy = doc.querySelector('meta[http-equiv="Content-Security-Policy"]')
  const directives = policy.content.split(';').map(value => value.trim())
  expect(directives).toContain("script-src 'self'")
  expect(directives).toContain("base-uri 'none'")
  expect(directives).toContain("object-src 'none'")
  expect(directives).toContain("form-action 'self'")
  expect(doc.querySelector('meta[http-equiv], script')).toBe(policy)
})

test.each(['nginx.conf', 'nginx.conf.template'])('%s protects the HTML shell and server responses', file => {
  const config = readFileSync(file, 'utf8')
  const shell = config.match(/location = \/index\.html\s*\{([^}]+)\}/)?.[1]
  expect(shell).toContain('add_header Cache-Control "no-store" always')
  expect(shell).toContain("frame-ancestors 'none'")
  expect(shell).toContain('add_header X-Frame-Options DENY always')
  expect(shell).toContain('add_header X-Content-Type-Options nosniff always')
  expect(config).toContain('location ~ /\\. {')
  expect(config).toContain('deny all;')
  expect(config).toContain('add_header Referrer-Policy strict-origin-when-cross-origin always;')
})

test('the API proxy preserves the browser host and port on redirects', () => {
  const config = readFileSync('nginx.conf', 'utf8')
  const api = config.match(/location \^~ \/api\/\s*\{([^}]+)\}/)?.[1]
  expect(api).toContain('proxy_set_header Host $http_host;')
  expect(api).toContain('proxy_set_header X-Forwarded-For $remote_addr;')
  expect(api).not.toContain('$proxy_add_x_forwarded_for')
})

test.each([
  ['/api/v1', ''],
  ['https://test-api.example.com/api/v1', ' https://test-api.example.com'],
  ['https://api.example.com:8443/api/v1', ' https://api.example.com:8443'],
  [undefined, ' http://localhost:8000'],
])('the built page limits backend connections and media origins for %s', (apiUrl, origin) => {
  const plugin = browserPolicy()
  plugin.configResolved({ env: { VITE_API_URL: apiUrl } })
  const html = plugin.transformIndexHtml(readFileSync('index.html', 'utf8'), {})
  const connect = html.match(/connect-src [^;]+/)[0]
  const imgSrc = html.match(/img-src [^;]+/)[0]
  const mediaSrc = html.match(/media-src [^;]+/)[0]
  expect(connect).toBe(`connect-src 'self'${origin} blob: https://generativelanguage.googleapis.com https://graph.facebook.com`)
  if (origin) {
    expect(imgSrc).toContain(`img-src 'self'${origin}`)
    expect(mediaSrc).toContain(`media-src 'self'${origin}`)
  } else {
    expect(imgSrc).not.toContain('http://localhost:8000')
    expect(mediaSrc).not.toContain('http://localhost:8000')
  }
  expect(html).toContain("script-src 'self';")
})

test('only the development server allows the React Refresh preamble', () => {
  const plugin = browserPolicy()
  plugin.configResolved({ env: { VITE_API_URL: '/api/v1' } })
  const html = plugin.transformIndexHtml(readFileSync('index.html', 'utf8'), { server: {} })
  expect(html).toContain("script-src 'self' 'unsafe-inline';")
  expect(html).not.toContain("'unsafe-eval'")
})

test.each(['https://*.railway.app/api/v1', 'file:///api/v1'])(
  'invalid backend origin %s fails the build',
  apiUrl => {
    expect(() => browserPolicy().configResolved({ env: { VITE_API_URL: apiUrl } }))
      .toThrow(/VITE_API_URL/)
  },
)
