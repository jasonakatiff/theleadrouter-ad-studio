import { createHash, createHmac } from 'node:crypto'

function sha256Hex(data) {
  return createHash('sha256').update(data).digest('hex')
}

function hmac(key, data) {
  return createHmac('sha256', key).update(data, 'utf8').digest()
}

function encodeS3Key(key) {
  return String(key)
    .split('/')
    .map((seg) => encodeURIComponent(seg))
    .join('/')
}

function signR2Request({ method, accountId, accessKeyId, secretAccessKey, bucket, key, headers = {}, payloadHash }) {
  const host = `${accountId}.r2.cloudflarestorage.com`
  const canonicalUri = `/${encodeURIComponent(bucket)}/${encodeS3Key(key)}`
  const now = new Date()
  const amzDate = now.toISOString().replace(/[:-]|\.\d{3}/g, '')
  const dateStamp = amzDate.slice(0, 8)
  const region = 'auto'
  const service = 's3'

  const allHeaders = {
    host,
    'x-amz-content-sha256': payloadHash,
    'x-amz-date': amzDate,
  }
  for (const [k, v] of Object.entries(headers)) {
    if (v !== undefined && v !== null) {
      allHeaders[k.toLowerCase()] = String(v).trim()
    }
  }

  const sortedKeys = Object.keys(allHeaders).sort()
  const canonicalHeaders = sortedKeys.map((k) => `${k}:${allHeaders[k]}\n`).join('')
  const signedHeaders = sortedKeys.join(';')

  const canonicalRequest = [
    method.toUpperCase(),
    canonicalUri,
    '',
    canonicalHeaders,
    signedHeaders,
    payloadHash,
  ].join('\n')

  const credentialScope = `${dateStamp}/${region}/${service}/aws4_request`
  const stringToSign = ['AWS4-HMAC-SHA256', amzDate, credentialScope, sha256Hex(canonicalRequest)].join('\n')

  const kDate = hmac(`AWS4${secretAccessKey}`, dateStamp)
  const kRegion = hmac(kDate, region)
  const kService = hmac(kRegion, service)
  const kSigning = hmac(kService, 'aws4_request')
  const signature = createHmac('sha256', kSigning).update(stringToSign, 'utf8').digest('hex')

  const authorization = `AWS4-HMAC-SHA256 Credential=${accessKeyId}/${credentialScope}, SignedHeaders=${signedHeaders}, Signature=${signature}`
  const outHeaders = { ...allHeaders, authorization }
  delete outHeaders.host

  return {
    url: `https://${host}${canonicalUri}`,
    headers: outHeaders,
  }
}

export async function putR2Object({
  accountId,
  accessKeyId,
  secretAccessKey,
  bucket,
  key,
  body,
  contentType,
  cacheControl = 'public, max-age=31536000, immutable',
}) {
  const buf = Buffer.isBuffer(body) ? body : Buffer.from(String(body), 'utf8')
  const payloadHash = sha256Hex(buf)
  const signed = signR2Request({
    method: 'PUT',
    accountId,
    accessKeyId,
    secretAccessKey,
    bucket,
    key,
    headers: {
      'content-type': contentType,
      'cache-control': cacheControl,
    },
    payloadHash,
  })
  const res = await fetch(signed.url, {
    method: 'PUT',
    headers: signed.headers,
    body: buf,
  })
  if (!res.ok) {
    const detail = await res.text().catch(() => '')
    throw new Error(`R2 PUT failed (${res.status}) for ${key}: ${detail.slice(0, 240)}`)
  }
}

export async function getR2ObjectJson({ accountId, accessKeyId, secretAccessKey, bucket, key }) {
  const emptyHash = sha256Hex(Buffer.alloc(0))
  const signed = signR2Request({
    method: 'GET',
    accountId,
    accessKeyId,
    secretAccessKey,
    bucket,
    key,
    payloadHash: emptyHash,
  })
  const res = await fetch(signed.url, {
    method: 'GET',
    headers: signed.headers,
  })
  if (res.status === 404) return null
  if (!res.ok) {
    const detail = await res.text().catch(() => '')
    throw new Error(`R2 GET failed (${res.status}) for ${key}: ${detail.slice(0, 240)}`)
  }
  return JSON.parse(await res.text())
}
