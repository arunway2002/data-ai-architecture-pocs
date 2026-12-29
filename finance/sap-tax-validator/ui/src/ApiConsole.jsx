import { useMemo, useState } from 'react'
import { api } from './api.js'
import { Message, useLoad } from './shared.jsx'

const INVOICE = { invoice_id: 'INV-2026-1001', vendor_name: 'Example GmbH', country_code: 'DE', tax_type: 'VAT', category: 'IT_SERVICES', net_amount: 1000, tax_rate: 7, tax_amount: 70, total_amount: 1070 }
const EXAMPLES = {
  '/validate-invoice': INVOICE,
  '/validate-invoice/rules': INVOICE,
  '/validate-invoices/batch': { invoices: [INVOICE, { ...INVOICE, invoice_id: 'INV-2026-1002', tax_rate: 19, tax_amount: 190, total_amount: 1190 }] },
  '/invoices/{invoice_id}/fields': { invoice_number: 'RE-2026-1011' },
}
const loadSpec = () => api('/openapi.json')

function Endpoint({ endpoint }) {
  const [values, setValues] = useState({})
  const [body, setBody] = useState(() => JSON.stringify(EXAMPLES[endpoint.path] || {}, null, 2))
  const [answer, setAnswer] = useState(null)
  const [busy, setBusy] = useState(false)
  const send = async event => {
    event.preventDefault()
    setBusy(true)
    const started = performance.now()
    try {
      let path = endpoint.path
      const query = new URLSearchParams()
      for (const p of endpoint.parameters) {
        const value = values[p.name] ?? ''
        if (p.in === 'path') path = path.replace(`{${p.name}}`, encodeURIComponent(value))
        else if (value !== '') query.set(p.name, value)
      }
      const response = await fetch('/api' + path + (query.size ? '?' + query : ''), {
        method: endpoint.method, ...(endpoint.hasJson && { body, headers: { 'Content-Type': 'application/json' } }),
      })
      const type = response.headers.get('Content-Type') || ''
      let text = type.includes('pdf') ? 'A PDF file was returned.' : await response.text()
      if (type.includes('json')) text = JSON.stringify(JSON.parse(text), null, 2)
      setAnswer({ status: `${response.status} ${response.statusText}`, ms: Math.round(performance.now() - started), text })
    } catch (e) {
      setAnswer({ status: 'No answer', ms: 0, text: e.message })
    } finally {
      setBusy(false)
    }
  }
  return (
    <section className="card">
      <h2><span className="method">{endpoint.method}</span> {endpoint.path}</h2>
      <p>{endpoint.description}</p>
      {endpoint.hasFile ? <p>Use the <a href="#/upload">Upload invoices</a> page to call this endpoint.</p> : (
        <form onSubmit={send}>
          <div className="filters">
            {endpoint.parameters.map(p => (
              <label key={p.in + p.name}>{p.name}{p.required && ' (required)'}
                <input required={p.required} value={values[p.name] ?? ''} placeholder={p.schema?.default?.toString() ?? ''} title={p.description} onChange={e => setValues({ ...values, [p.name]: e.target.value })} />
              </label>
            ))}
          </div>
          {endpoint.hasJson && <label>Request body (JSON)<textarea rows={Math.min(14, body.split('\n').length + 1)} value={body} onChange={e => setBody(e.target.value)} spellCheck="false" /></label>}
          <button className="primary" disabled={busy}>{busy ? 'Waiting…' : 'Send'}</button>
        </form>
      )}
      {answer && <><p role="status"><b>{answer.status}</b> in {answer.ms} ms</p><pre>{answer.text}</pre></>}
    </section>
  )
}

export default function ApiConsole() {
  const { data, error } = useLoad(loadSpec)
  const [selected, setSelected] = useState('GET /reports/summary')
  const endpoints = useMemo(() => Object.entries(data?.paths || {}).flatMap(([path, methods]) => Object.entries(methods).map(([method, e]) => {
    const content = e.requestBody?.content || {}
    return { key: `${method.toUpperCase()} ${path}`, path, method: method.toUpperCase(), description: e.description || e.summary, group: e.tags?.[0] || 'Single invoice as JSON',
      parameters: e.parameters || [], hasJson: 'application/json' in content, hasFile: 'multipart/form-data' in content }
  })), [data])
  const groups = Object.groupBy(endpoints, e => e.group)
  const endpoint = endpoints.find(e => e.key === selected)
  return (
    <>
      <h1>API endpoints</h1>
      <Message error={error} />
      <div className="columns side">
        <section className="card list">
          {Object.entries(groups).map(([group, items]) => (
            <div key={group}><h2>{group}</h2>{items.map(e => <button type="button" key={e.key} aria-pressed={e.key === selected} onClick={() => setSelected(e.key)}><span className="method">{e.method}</span> {e.path}</button>)}</div>
          ))}
        </section>
        {endpoint && <Endpoint key={endpoint.key} endpoint={endpoint} />}
      </div>
    </>
  )
}
