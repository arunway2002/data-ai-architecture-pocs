import { useState } from 'react'
import { api } from './api.js'
import { Message, StatusBadge } from './shared.jsx'

const OUTCOME = { PROCESSED: 'Processed', ALREADY_PROCESSED: 'Already processed earlier', REJECTED: 'Refused' }

export default function Upload() {
  const [files, setFiles] = useState([])
  const [results, setResults] = useState(null)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const [over, setOver] = useState(false)

  const run = async request => {
    setBusy(true)
    setError(null)
    setResults(null)
    try {
      setResults((await request()).results)
      setFiles([])
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }
  const upload = () => run(() => {
    const body = new FormData()
    files.forEach(file => body.append('files', file))
    return api('/invoices/upload', { method: 'POST', body })
  })
  const choose = list => { setFiles([...list]); setResults(null); setError(null) }
  return (
    <>
      <h1>Upload invoices</h1>
      <div className="columns">
        <section className="card">
          <h2>From your computer</h2>
          <p>The PDFs are saved in the <code>input_invoice</code> folder, then read and validated.</p>
          <label className={over ? 'drop over' : 'drop'} onDragOver={e => { e.preventDefault(); setOver(true) }} onDragLeave={() => setOver(false)}
            onDrop={e => { e.preventDefault(); setOver(false); choose(e.dataTransfer.files) }}>
            <input type="file" accept="application/pdf,.pdf" multiple onChange={e => { choose(e.target.files); e.target.value = '' }} />
            Drop PDF files here, or select to choose them (up to 20 files, 10 MB each)
          </label>
          {files.length > 0 && <ul>{files.map((f, n) => <li key={n}>{f.name} ({Math.ceil(f.size / 1024)} KB)</li>)}</ul>}
          <button type="button" className="primary" disabled={busy || files.length === 0} onClick={upload}>Upload and validate{files.length > 0 && ` ${files.length} file${files.length > 1 ? 's' : ''}`}</button>
        </section>
        <section className="card">
          <h2>From the input_invoice folder</h2>
          <p>Reads every PDF that you copied to <code>input_invoice</code>. Files that were processed before are skipped.</p>
          <button type="button" disabled={busy} onClick={() => run(() => api('/invoices/process-folder', { method: 'POST' }))}>Process folder</button>
        </section>
      </div>
      {busy && <Message>Working…</Message>}
      <Message error={error} />
      {results && (
        <section className="card">
          <h2>Results ({results.length})</h2>
          {results.length === 0 && <p>There are no PDF files in the folder.</p>}
          <div className="scroll">
            <table>
              <thead><tr><th>File</th><th>Result</th><th>Tax validation</th><th /></tr></thead>
              <tbody>{results.map((r, n) => (
                <tr key={n}><td>{r.file}</td><td>{OUTCOME[r.outcome]}{r.message && `: ${r.message}`}</td><td>{r.status ? <StatusBadge status={r.status} /> : '–'}</td>
                  <td>{r.invoice_id && <a href={`#/invoice/${r.invoice_id}`}>Open</a>}</td></tr>
              ))}</tbody>
            </table>
          </div>
        </section>
      )}
    </>
  )
}
