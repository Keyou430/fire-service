// Dedicated single-origin LAN lab proxy. No production upstream or credentials.
import http from 'node:http'
import fs from 'node:fs/promises'
import net from 'node:net'

const config = JSON.parse(await fs.readFile(process.argv[2], 'utf8'))
if (config.mode !== 'isolated_lan_publication_test' || !Number.isInteger(config.backend_port) || config.backend_port < 1024 || config.backend_port > 65535) throw Error('Explicit isolated lab configuration required')
const origin = new URL(config.origin)
if (origin.protocol !== 'http:' || net.isIP(origin.hostname) !== 4 || !origin.port || origin.username || origin.password || origin.pathname !== '/' || origin.search || origin.hash) throw Error('Use one explicit HTTP IPv4 origin')
const [network, prefixText] = config.subnet.split('/')
const prefix = Number(prefixText)
if (net.isIP(network) !== 4 || !Number.isInteger(prefix) || prefix < 16 || prefix > 32) throw Error('A restricted IPv4 LAN subnet is required')
const ipv4 = value => value.split('.').reduce((result, octet) => ((result << 8) | Number(octet)) >>> 0, 0)
const mask = (0xffffffff << (32 - prefix)) >>> 0
const inSubnet = value => net.isIP(value) === 4 && ((ipv4(value) & mask) >>> 0) === ((ipv4(network) & mask) >>> 0)
if (!inSubnet(origin.hostname)) throw Error('The listening address must belong to the configured LAN subnet')
if (!Number.isFinite(config.expires_at) || config.expires_at * 1000 <= Date.now()) throw Error('Test window expired')
const allowedHosts = new Set([origin.host, '127.0.0.1:' + origin.port])
const server = http.createServer((request, response) => {
  const reject = (status, message) => { request.resume(); response.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store', 'Connection': 'close' }); response.end(JSON.stringify({ code: status, msg: message })) }
  const peer = request.socket.remoteAddress || ''
  if (peer !== '127.0.0.1' && !inSubnet(peer)) return reject(403, '仅限配置的内网子网进行测试')
  if (!allowedHosts.has(request.headers.host)) return reject(403, '测试地址不匹配')
  if (Date.now() >= config.expires_at * 1000) return reject(410, '本轮内网发布测试已到期')
  if (!request.url.startsWith('/') || request.url.startsWith('//')) return reject(400, 'Invalid path')
  if (request.headers.host !== origin.host && ['GET', 'HEAD'].includes(request.method)) {
    response.writeHead(302, { Location: config.origin + request.url, 'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer' }); return response.end()
  }
  const headers = { ...request.headers, host: origin.host }
  for (const name of ['connection', 'proxy-connection', 'proxy-authorization', 'x-forwarded-for', 'x-forwarded-host', 'x-forwarded-proto']) delete headers[name]
  const upstream = http.request({ hostname: '127.0.0.1', port: config.backend_port, path: request.url, method: request.method, headers }, result => {
    response.writeHead(result.statusCode, result.headers)
    result.pipe(response)
    result.on('error', () => response.destroy())
  })
  // 同步核对包含多次上游读写，等待须长于管理页180秒；其他请求保留原超时。
  const syncing = request.method === 'POST' && /^\/api\/fire\/admin\/v1\/articles\/[^/]+\/yiyi\/previews$/.test(request.url.split('?')[0])
  upstream.setTimeout(syncing ? 190000 : 120000, () => upstream.destroy(Error('Test backend timeout')))
  upstream.on('error', () => { if (!response.headersSent) reject(503, '测试后端暂不可用，请联系测试发起人'); else response.destroy() })
  request.on('aborted', () => upstream.destroy())
  request.pipe(upstream)
})
server.on('error', error => { console.error(error.message); process.exitCode = 1 })
server.listen(Number(origin.port), '0.0.0.0', () => console.log(JSON.stringify({ origin: config.origin, isolated: true, subnet: config.subnet, backend: '127.0.0.1:' + config.backend_port, accessTicketLogged: false })))
