import { useCallback, useState } from 'react'
import { McpClient } from './api.js'
import { Message, useLoad } from './shared.jsx'

const EXAMPLES = {
  get_tax_rule: { country_code: 'DE', tax_type: 'VAT', category: 'IT_SERVICES' },
  get_sap_tax_rate: { country_code: 'US', tax_code: 'I1', jurisdiction_code: 'NY06151000' },
  search_invoices: { status: 'TAX_MISMATCH' },
  get_invoice_validation: { invoice_id: '1' },
}

const connect = async () => {
  const client = new McpClient()
  const info = await client.connect()
  const { tools } = await client.send('tools/list', {})
  return { client, info, tools }
}

function typed(text, schema) {
  const types = [schema.type, ...(schema.anyOf || []).map(s => s.type)]
  if (types.includes('boolean')) return text === 'true'
  if (types.includes('number') || types.includes('integer')) return Number(text)
  return text
}

function Tool({ tool, call }) {
  const properties = Object.entries(tool.inputSchema.properties || {})
  const required = tool.inputSchema.required || []
  const [values, setValues] = useState(EXAMPLES[tool.name] || {})
  const [answer, setAnswer] = useState(null)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const run = async event => {
    event.preventDefault()
    setBusy(true)
    setError(null)
    setAnswer(null)
    try {
      const parameters = Object.fromEntries(properties.filter(([name]) => (values[name] ?? '') !== '').map(([name, schema]) => [name, typed(values[name], schema)]))
      const result = await call(tool.name, parameters)
      const text = result.content.map(c => c.text).join('\n')
      if (result.isError) throw new Error(text)
      setAnswer(JSON.stringify(JSON.parse(text), null, 2))
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <section className="card">
      <h2>{tool.name}</h2>
      <p>{tool.description}</p>
      {tool.name === 'record_validation_audit' && <p className="hint">This tool adds a row to the audit log.</p>}
      <form onSubmit={run}>
        <div className="filters">
          {properties.map(([name, schema]) => (
            <label key={name}>{name}{required.includes(name) && ' (required)'}
              {schema.type === 'boolean'
                ? <select required={required.includes(name)} value={values[name] ?? ''} onChange={e => setValues({ ...values, [name]: e.target.value })}><option value="" /><option>true</option><option>false</option></select>
                : <input required={required.includes(name)} type={['number', 'integer'].includes(schema.type) ? 'number' : 'text'} step="any" value={values[name] ?? ''} placeholder={schema.default?.toString() ?? ''} onChange={e => setValues({ ...values, [name]: e.target.value })} />}
            </label>
          ))}
        </div>
        <button className="primary" disabled={busy}>{busy ? 'Running…' : 'Run tool'}</button>
      </form>
      <Message error={error} />
      {answer && <pre>{answer}</pre>}
    </section>
  )
}

export default function McpConsole() {
  const { data, error, reload } = useLoad(connect)
  const [selected, setSelected] = useState('get_sap_tax_rate')
  const call = useCallback((name, parameters) => data.client.send('tools/call', { name, arguments: parameters }), [data])
  const tool = data?.tools.find(t => t.name === selected)
  return (
    <>
      <h1>MCP tools</h1>
      <Message error={error} />
      {!data && !error && <p>Connecting…</p>}
      {(data || error) && <p>{data && <>Connected to {data.info.serverInfo.name} at <code>/mcp/</code>. </>}<button type="button" onClick={reload}>Reconnect</button></p>}
      {data && (
        <div className="columns side">
          <section className="card list">{data.tools.map(t => <button type="button" key={t.name} aria-pressed={t.name === selected} onClick={() => setSelected(t.name)}>{t.name}</button>)}</section>
          {tool && <Tool key={tool.name} tool={tool} call={call} />}
        </div>
      )}
    </>
  )
}
