import { useCallback, useState } from 'react'
import { api, queryString } from './api.js'
import { Message, time, useLoad } from './shared.jsx'

const loadOverview = async () => {
  const [{ tables }, { runs }] = await Promise.all([api('/sap/tables'), api('/sap/load-runs')])
  return { tables, runs }
}

function Rows({ table }) {
  const [search, setSearch] = useState('')
  const load = useCallback(() => api(`/sap/tables/${table.table}` + queryString({ search })), [table.table, search])
  const { data, error } = useLoad(load)
  return (
    <section className="card">
      <div className="row"><h2>{table.table}: {table.title}</h2><label>Search <input type="search" value={search} onChange={e => setSearch(e.target.value)} /></label></div>
      <p>{table.purpose}. The first 100 rows are shown. <span className="hint">Point at a column name to see what it means. * marks a key field.</span></p>
      <Message error={error} />
      {data?.rows.length === 0 && <p>No rows.</p>}
      {data?.rows.length > 0 && (
        <div className="scroll tall">
          <table>
            <thead><tr>{table.columns.map(c => <th key={c.name} title={`${c.description} (${c.type})`}>{c.name}{c.key && '*'}</th>)}</tr></thead>
            <tbody>{data.rows.map((row, n) => <tr key={n}>{table.columns.map(c => <td key={c.name} className="nowrap">{row[c.name.toLowerCase()]}</td>)}</tr>)}</tbody>
          </table>
        </div>
      )}
    </section>
  )
}

export default function SapData() {
  const { data, error, reload } = useLoad(loadOverview)
  const [selected, setSelected] = useState('LFA1')
  const [revalidate, setRevalidate] = useState(true)
  const [report, setReport] = useState(null)
  const [problem, setProblem] = useState(null)
  const [busy, setBusy] = useState(false)
  const load = async () => {
    setBusy(true)
    setProblem(null)
    setReport(null)
    try {
      setReport(await api('/sap/load' + queryString({ revalidate }), { method: 'POST' }))
      reload()
    } catch (e) {
      setProblem(e.message)
    } finally {
      setBusy(false)
    }
  }
  const table = data?.tables.find(t => t.table === selected)
  const last = data?.runs[0]
  return (
    <>
      <h1>SAP data</h1>
      <section className="card">
        <h2>Load the CSV files</h2>
        <p>Reads every CSV in the <code>sapinput</code> folder into PostgreSQL. Rows with the same SAP key are updated.
          {last && ` Last load: ${time(last.started_at)}, ${last.rows_loaded} rows from ${last.files} files, ${last.rows_rejected} rejected.`}</p>
        <div className="row start">
          <button type="button" className="primary" disabled={busy} onClick={load}>{busy ? 'Loading…' : 'Load SAP data'}</button>
          <label className="check"><input type="checkbox" checked={revalidate} onChange={e => setRevalidate(e.target.checked)} /> Validate stored invoices again</label>
        </div>
        <Message error={problem || error} />
        {report && (
          <>
            <Message>{report.rows_loaded} rows loaded from {report.files.length} files.{report.invoices_revalidated != null && ` ${report.invoices_revalidated} invoices validated again.`}</Message>
            {report.warnings.map(w => <Message key={w}>Warning: {w}</Message>)}
            {report.files.filter(f => f.status !== 'LOADED').map(f => <Message key={f.file} error={`${f.file}: ${f.message || `${f.rows_rejected} rows rejected. ` + f.rejects.map(r => `Line ${r.line}: ${r.reason}`).join('; ')}`} />)}
          </>
        )}
      </section>
      {data && (
        <section className="card">
          <h2>Tables</h2>
          <div className="chips">{data.tables.map(t => <button type="button" key={t.table} aria-pressed={t.table === selected} title={t.title} onClick={() => setSelected(t.table)}>{t.table} <span>{t.rows}</span></button>)}</div>
        </section>
      )}
      {table && <Rows key={table.table + (last?.run_id || 0)} table={table} />}
    </>
  )
}
