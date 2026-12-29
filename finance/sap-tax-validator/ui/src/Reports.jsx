import { useCallback, useState } from 'react'
import { api, queryString } from './api.js'
import { Confidence, ISSUES, Message, money, signed, STATUS, StatusBadge, useLoad } from './shared.jsx'

const PAGE_SIZE = 20

function Filters({ filters, change, clear }) {
  const field = (label, control) => <label>{label}{control}</label>
  const input = (name, type, props) => <input type={type} value={filters[name] || ''} onChange={e => change(name, e.target.value)} {...props} />
  const select = (name, options) => (
    <select value={filters[name] || ''} onChange={e => change(name, e.target.value)}>
      <option value="">All</option>
      {options.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
    </select>
  )
  return (
    <section className="filters" aria-label="Filters">
      {field('Country', select('country', [['DE', 'Germany'], ['US', 'United States']]))}
      {field('Status', select('status', Object.entries(STATUS).map(([k, s]) => [k, s.label])))}
      {field('Issue', select('issue_code', Object.entries(ISSUES)))}
      {field('Vendor', input('vendor', 'search', { placeholder: 'Part of the name' }))}
      {field('Invoice, order or file', input('search', 'search', { placeholder: 'Part of the number' }))}
      {field('Invoice date from', input('date_from', 'date'))}
      {field('Invoice date to', input('date_to', 'date'))}
      {field('Tax difference at least', input('min_variance', 'number', { min: 0, step: 'any', placeholder: '0.00' }))}
      {field('Confidence at most', select('max_confidence', [['0.95', '95%'], ['0.9', '90%'], ['0.8', '80%'], ['0.65', '65%']]))}
      <button type="button" onClick={clear}>Clear filters</button>
    </section>
  )
}

function IssueChart({ issues, onPick }) {
  const most = Math.max(1, ...issues.map(i => i.invoices))
  return (
    <section className="card">
      <h2>Invoices by issue</h2>
      <p className="hint">Select an issue to filter the list.</p>
      {issues.length === 0 && <p>No issues.</p>}
      <div className="bars">
        {issues.map(i => (
          <button key={i.code} type="button" className="bar-row" onClick={() => onPick(i.code)} title={`${ISSUES[i.code] || i.code}: ${i.invoices} invoice(s), ${i.severity.toLowerCase()}`}>
            <span>{ISSUES[i.code] || i.code}</span>
            <span className="track"><span className="bar" style={{ width: `${i.invoices / most * 88}%` }} /><b>{i.invoices}</b></span>
          </button>
        ))}
      </div>
    </section>
  )
}

function VendorTable({ vendors }) {
  return (
    <section className="card">
      <h2>Tax differences by vendor</h2>
      <p className="hint">Invoices with a tax mismatch only.</p>
      <div className="scroll">
        <table>
          <thead><tr><th>Vendor</th><th className="num">Invoices</th><th className="num">Mismatches</th><th className="num">Overcharged</th><th className="num">Undercharged</th><th /></tr></thead>
          <tbody>
            {vendors.map(v => (
              <tr key={v.vendor_name + v.currency}>
                <td>{v.vendor_name}</td><td className="num">{v.invoices}</td><td className="num">{v.tax_mismatches}</td>
                <td className="num">{money(v.overcharged)}</td><td className="num">{money(v.undercharged)}</td><td>{v.currency}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

export default function Reports({ filters, setFilters }) {
  const [page, setPage] = useState(0)
  const query = queryString(filters)
  const load = useCallback(async () => {
    const [summary, list] = await Promise.all([
      api('/reports/summary' + query),
      api('/invoices' + queryString({ ...filters, limit: PAGE_SIZE, offset: page * PAGE_SIZE })),
    ])
    return { summary, list }
  }, [query, page]) // query changes whenever filters does
  const { data, error } = useLoad(load)
  const change = (name, value) => { setPage(0); setFilters(old => ({ ...old, [name]: value })) }
  const clear = () => { setPage(0); setFilters({}) }

  const count = status => data.summary.by_status.find(s => s.status === status)?.invoices || 0
  return (
    <>
      <h1>Tax validation reports</h1>
      <Filters filters={filters} change={change} clear={clear} />
      <Message error={error} />
      {!data && !error && <p>Loading…</p>}
      {data && data.list.total === 0 && !query && (
        <p className="message">There are no invoices yet. First load the data on <a href="#/sap">SAP data</a>, then process invoices on <a href="#/upload">Upload invoices</a>.</p>
      )}
      {data && (data.list.total > 0 || query) && (
        <>
          <section className="tiles">
            <button type="button" className="tile" onClick={() => change('status', '')}><span>Invoices</span><b>{data.summary.invoices}</b></button>
            {Object.keys(STATUS).map(s => (
              <button type="button" className="tile" key={s} onClick={() => change('status', s)}><StatusBadge status={s} /><b>{count(s)}</b></button>
            ))}
          </section>
          <section className="tiles">
            {data.summary.by_currency.map(c => (
              <div className="tile wide" key={c.currency}>
                <span>Tax in {c.currency}</span>
                <dl>
                  <div><dt>On invoices</dt><dd>{money(c.claimed_tax)}</dd></div>
                  <div><dt>Overcharged</dt><dd>{money(c.overcharged)}</dd></div>
                  <div><dt>Undercharged</dt><dd>{money(c.undercharged)}</dd></div>
                </dl>
              </div>
            ))}
          </section>
          <div className="columns">
            <IssueChart issues={data.summary.by_issue} onPick={code => change('issue_code', code)} />
            <VendorTable vendors={data.summary.by_vendor} />
          </div>
          <section className="card">
            <div className="row">
              <h2>Invoices ({data.list.total})</h2>
              <a className="button" href={'/api/invoices/export.csv' + query}>Export CSV</a>
            </div>
            <div className="scroll">
              <table>
                <thead>
                  <tr><th>Invoice</th><th>Date</th><th>Vendor</th><th>Country</th><th>Status</th><th>Issues</th><th className="num">Tax on invoice</th><th className="num">Tax by SAP</th><th className="num">Difference</th><th /><th>Confidence</th></tr>
                </thead>
                <tbody>
                  {data.list.invoices.map(i => (
                    <tr key={i.invoice_id}>
                      <td><a href={`#/invoice/${i.invoice_id}`}>{i.invoice_number || i.file_name}</a></td>
                      <td className="nowrap">{i.invoice_date || '–'}</td><td>{i.vendor_name || '–'}</td><td>{i.country_code || '–'}</td>
                      <td><StatusBadge status={i.status} /></td>
                      <td>{i.issue_codes.map(c => ISSUES[c] || c).join(', ') || '–'}</td>
                      <td className="num">{money(i.tax_amount)}</td><td className="num">{money(i.expected_tax_amount)}</td><td className="num">{signed(i.tax_variance)}</td><td>{i.currency}</td>
                      <td><Confidence value={i.overall_confidence} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {data.list.total === 0 && <p>No invoice matches these filters.</p>}
            {data.list.total > PAGE_SIZE && (
              <div className="row pager">
                <button type="button" disabled={page === 0} onClick={() => setPage(page - 1)}>Previous</button>
                <span>{page * PAGE_SIZE + 1}–{Math.min((page + 1) * PAGE_SIZE, data.list.total)} of {data.list.total}</span>
                <button type="button" disabled={(page + 1) * PAGE_SIZE >= data.list.total} onClick={() => setPage(page + 1)}>Next</button>
              </div>
            )}
          </section>
        </>
      )}
    </>
  )
}
