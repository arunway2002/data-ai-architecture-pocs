import { useEffect, useState } from 'react'
import Reports from './Reports.jsx'
import Invoice from './Invoice.jsx'
import Upload from './Upload.jsx'
import SapData from './SapData.jsx'
import ApiConsole from './ApiConsole.jsx'
import McpConsole from './McpConsole.jsx'

const PAGES = [
  ['reports', 'Reports', Reports],
  ['upload', 'Upload invoices', Upload],
  ['sap', 'SAP data', SapData],
  ['api', 'API endpoints', ApiConsole],
  ['mcp', 'MCP tools', McpConsole],
]

const readHash = () => window.location.hash.replace(/^#\/?/, '').split('/')

export default function App() {
  const [[page, id], setRoute] = useState(readHash)
  // Kept here so that the filters survive a visit to an invoice
  const [filters, setFilters] = useState({})
  useEffect(() => {
    const update = () => { setRoute(readHash()); window.scrollTo(0, 0) }
    window.addEventListener('hashchange', update)
    return () => window.removeEventListener('hashchange', update)
  }, [])
  const Page = PAGES.find(([key]) => key === page)?.[2] || Reports
  const active = page === 'invoice' || Page === Reports ? 'reports' : page
  return (
    <>
      <header>
        <strong>Tax Validator</strong>
        <nav>
          {PAGES.map(([key, label]) => <a key={key} href={`#/${key}`} aria-current={active === key ? 'page' : undefined}>{label}</a>)}
        </nav>
      </header>
      <main>{page === 'invoice' ? <Invoice key={id} id={id} /> : <Page filters={filters} setFilters={setFilters} />}</main>
    </>
  )
}
