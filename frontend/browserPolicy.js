function backendOrigin(apiUrl) {
  if (apiUrl.startsWith('/') && !apiUrl.startsWith('//')) return ''
  const url = new URL(apiUrl)
  if (!['http:', 'https:'].includes(url.protocol) || !/^[a-z0-9.:[\]-]+$/i.test(url.hostname)) {
    throw new Error('VITE_API_URL requires an HTTP(S) host or a path starting with /')
  }
  return url.origin
}

export function browserPolicy() {
  let origin
  return {
    name: 'browser-policy',
    configResolved({ env }) {
      origin = backendOrigin(env.VITE_API_URL || 'http://localhost:8000/api/v1')
    },
    transformIndexHtml(html, { server }) {
      if (origin) {
        html = html
          .replace("connect-src 'self'", `connect-src 'self' ${origin}`)
          .replace("img-src 'self'", `img-src 'self' ${origin}`)
          .replace("media-src 'self'", `media-src 'self' ${origin}`)
      }
      // React Refresh injects an inline preamble during development.
      return server ? html.replace("script-src 'self';", "script-src 'self' 'unsafe-inline';") : html
    },
  }
}
