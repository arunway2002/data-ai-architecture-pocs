/** Calls the REST API. Throws an Error with the server's own message when it fails. */
export async function api(path, options = {}) {
  const { json, ...rest } = options
  if (json !== undefined) {
    rest.body = JSON.stringify(json)
    rest.headers = { 'Content-Type': 'application/json' }
  }
  let response
  try {
    response = await fetch('/api' + path, rest)
  } catch {
    throw new Error('The API cannot be reached. Is the tax_validator_service container running?')
  }
  const text = await response.text()
  let body
  try {
    body = JSON.parse(text)
  } catch {
    body = text
  }
  if (!response.ok) {
    const detail = body?.detail
    const message = Array.isArray(detail) ? detail.map(d => `${d.loc?.slice(1).join('.')}: ${d.msg}`).join('; ') : detail
    throw new Error(message || `The request failed with status ${response.status}`)
  }
  return body
}

export function queryString(filters) {
  const used = Object.entries(filters).filter(([, value]) => value !== '' && value != null)
  return used.length ? '?' + new URLSearchParams(used) : ''
}

/** A small MCP client: JSON-RPC over streamable HTTP, straight from the browser. */
export class McpClient {
  id = 0
  session = null

  async send(method, params, notification = false) {
    const headers = { 'Content-Type': 'application/json', Accept: 'application/json, text/event-stream' }
    if (this.session) headers['Mcp-Session-Id'] = this.session
    const message = { jsonrpc: '2.0', method, params }
    if (!notification) message.id = ++this.id
    const response = await fetch('/mcp/', { method: 'POST', headers, body: JSON.stringify(message) })
    this.session = response.headers.get('Mcp-Session-Id') || this.session
    if (!response.ok) throw new Error(`The MCP server answered with status ${response.status}`)
    if (notification) return null
    const text = await response.text()
    const data = response.headers.get('Content-Type')?.includes('event-stream')
      ? text.split('\n').filter(line => line.startsWith('data:')).map(line => line.slice(5)).find(line => line.includes(`"id":${message.id}`))
      : text
    const reply = JSON.parse(data)
    if (reply.error) throw new Error(reply.error.message)
    return reply.result
  }

  async connect() {
    const info = await this.send('initialize', { protocolVersion: '2025-03-26', capabilities: {}, clientInfo: { name: 'tax-validator-ui', version: '2.0.0' } })
    await this.send('notifications/initialized', {}, true)
    return info
  }
}
