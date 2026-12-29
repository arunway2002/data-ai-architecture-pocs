import { useCallback, useState } from 'react'
import { api } from './api.js'
import { Confidence, ISSUES, Message, money, rate, signed, StatusBadge, time, useLoad, words } from './shared.jsx'

const METHODS = {
  LABEL: 'Clear label', ALIAS_LABEL: 'General label', POSITION: 'Position on the page', PATTERN: 'Pattern without label',
  DERIVED: 'Derived', TABLE: 'Line item table', MANUAL: 'Entered by a person', NOT_FOUND: 'Not found',
}

function FieldRow({ field, editable, onSave }) {
  const [draft, setDraft] = useState(null)
  const submit = event => {
    event.preventDefault()
    onSave(field.field_name, draft).then(ok => ok && setDraft(null))
  }
  return (
    <tr>
      <td>{words(field.field_name)}</td>
      <td>
        {draft === null ? <>{field.extracted_value ?? <em>missing</em>} {editable && <button type="button" className="link" aria-label={`Correct ${words(field.field_name)}`} onClick={() => setDraft(field.extracted_value ?? '')}>Correct</button>}</> : (
          <form className="inline" onSubmit={submit}>
            <input autoFocus required aria-label={words(field.field_name)} type={field.field_name === 'invoice_date' ? 'date' : 'text'} value={draft} onChange={e => setDraft(e.target.value)} />
            <button className="primary">Save</button><button type="button" onClick={() => setDraft(null)}>Cancel</button>
          </form>
        )}
      </td>
      <td><Confidence value={field.confidence_score} /></td>
      <td className="small">{METHODS[field.method]}{field.method !== 'NOT_FOUND' && `; ${field.reason}`}</td>
    </tr>
  )
}

export default function Invoice({ id }) {
  const load = useCallback(() => api(`/invoices/${encodeURIComponent(id)}`), [id])
  const { data: invoice, error, reload } = useLoad(load)
  const [problem, setProblem] = useState(null)
  const [busy, setBusy] = useState(false)

  const run = async action => {
    setBusy(true)
    setProblem(null)
    try {
      await action()
      reload()
      return true
    } catch (e) {
      setProblem(e.message)
      return false
    } finally {
      setBusy(false)
    }
  }
  if (!invoice) return error ? <Message error={error} /> : <p>Loading…</p>
  return (
    <>
      <p><a href="#/reports">← Back to the reports</a></p>
      <div className="row">
        <h1>Invoice {invoice.invoice_number || invoice.file_name} <StatusBadge status={invoice.status} /></h1>
        <button type="button" disabled={busy} onClick={() => run(() => api(`/invoices/${id}/validate`, { method: 'POST' }))}>Validate again</button>
      </div>
      <Message error={problem || error} />
      <section className="tiles">
        <div className="tile"><span>Tax on invoice</span><b>{money(invoice.tax_amount)} {invoice.currency}</b></div>
        <div className="tile"><span>Tax by SAP</span><b>{money(invoice.expected_tax_amount)} {invoice.expected_tax_amount != null && invoice.currency}</b></div>
        <div className="tile"><span>Difference</span><b>{signed(invoice.tax_variance)} {invoice.tax_variance != null && invoice.currency}</b></div>
        <div className="tile"><span>Confidence</span><b><Confidence value={invoice.overall_confidence} /></b></div>
      </section>

      <section className="card">
        <h2>Validation result</h2>
        {invoice.issues.length === 0 ? <p>{invoice.summary}</p> : (
          <div className="scroll">
            <table>
              <thead><tr><th>Severity</th><th>Issue</th><th>Details</th><th>Expected</th><th>On invoice</th></tr></thead>
              <tbody>{invoice.issues.map((i, n) => (
                <tr key={n}><td>{i.severity === 'ERROR' ? 'Error' : 'Warning'}</td><td>{ISSUES[i.code] || i.code}</td><td>{i.message}</td><td>{i.expected ?? '–'}</td><td>{i.actual ?? '–'}</td></tr>
              ))}</tbody>
            </table>
          </div>
        )}
      </section>

      <div className="columns">
        <section className="card">
          <h2>Extracted fields</h2>
          <p className="hint">The score shows how the value was found and whether it agrees with SAP and with the other amounts.</p>
          <div className="scroll">
            <table>
              <thead><tr><th>Field</th><th>Value</th><th>Confidence</th><th>Why</th></tr></thead>
              <tbody>{invoice.fields.map(f => (
                <FieldRow key={f.field_name} field={f} editable={invoice.editable_fields.includes(f.field_name)}
                  onSave={(name, value) => run(() => api(`/invoices/${id}/fields`, { method: 'PATCH', json: { [name]: value } }))} />
              ))}</tbody>
            </table>
          </div>
        </section>
        <section className="card">
          <div className="row"><h2>PDF</h2><a href={`/api/invoices/${id}/pdf`} target="_blank" rel="noreferrer">Open in a new tab</a></div>
          <iframe title="Invoice PDF" src={`/api/invoices/${id}/pdf`} />
        </section>
      </div>

      <section className="card">
        <h2>Lines ({invoice.lines.length})</h2>
        <div className="scroll">
          <table>
            <thead><tr><th>Item</th><th>Description</th><th className="num">Quantity</th><th className="num">Price</th><th className="num">Net</th><th className="num">Rate on invoice</th><th className="num">Rate by SAP</th><th>Tax code</th><th>Jurisdiction</th><th>Lowest confidence</th></tr></thead>
            <tbody>{invoice.lines.map(l => (
              <tr key={l.line_id} className={l.expected_tax_rate != null && l.expected_tax_rate !== l.claimed_tax_rate ? 'wrong' : ''}>
                <td>{l.po_item}</td><td>{l.description}</td><td className="num">{l.quantity} {l.unit}</td><td className="num">{money(l.unit_price)}</td><td className="num">{money(l.net_amount)}</td>
                <td className="num">{rate(l.claimed_tax_rate)}</td><td className="num">{rate(l.expected_tax_rate)}</td><td>{l.tax_code || '–'}</td><td>{l.jurisdiction_code || '–'}</td>
                <td><Confidence value={Math.min(...Object.values(l.confidence))} /></td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      </section>

      <section className="card">
        <h2>Validation history</h2>
        <ul>{invoice.history.map(h => <li key={h.result_id}>{time(h.validated_at)} <StatusBadge status={h.status} /></li>)}</ul>
      </section>
    </>
  )
}
