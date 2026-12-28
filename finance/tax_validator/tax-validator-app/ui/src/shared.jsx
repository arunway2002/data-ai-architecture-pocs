import { useCallback, useEffect, useState } from 'react'

export const STATUS = {
  PASSED: { label: 'Passed', icon: '✓', tone: 'good' },
  TAX_MISMATCH: { label: 'Tax mismatch', icon: '✕', tone: 'critical' },
  FAILED: { label: 'Failed', icon: '!', tone: 'serious' },
  NEEDS_REVIEW: { label: 'Needs review', icon: '?', tone: 'warning' },
}

export const ISSUES = {
  TAX_RATE_MISMATCH: 'Wrong tax rate',
  TAX_AMOUNT_MISMATCH: 'Wrong tax amount',
  TAX_RULE_NOT_FOUND: 'No SAP tax rate',
  TOTAL_MISMATCH: 'Total does not add up',
  NET_MISMATCH: 'Net does not match lines',
  LINE_AMOUNT_MISMATCH: 'Line amount is wrong',
  VENDOR_NOT_FOUND: 'Vendor not in SAP',
  VENDOR_BLOCKED: 'Vendor is blocked',
  VENDOR_TAX_ID_MISMATCH: 'Vendor tax ID differs',
  VENDOR_NAME_DIFFERS: 'Vendor name differs',
  PO_NOT_FOUND: 'Purchase order not in SAP',
  PO_ITEM_NOT_FOUND: 'Order item not found',
  PO_VENDOR_MISMATCH: 'Order of another vendor',
  CURRENCY_MISMATCH: 'Currency differs from order',
  DUPLICATE_INVOICE: 'Duplicate invoice',
  CROSS_BORDER: 'Cross-border invoice',
  MISSING_FIELD: 'Field is missing',
  LOW_CONFIDENCE: 'Low confidence',
  NO_LINES: 'No line items',
  NO_TEXT: 'No text (scan)',
  PRICE_DIFFERS_FROM_PO: 'Price differs from order',
  QUANTITY_ABOVE_PO: 'Quantity above order',
  LINE_TEXT_DIFFERS: 'Line text differs',
}

export const words = name => {
  const text = name.replaceAll('_', ' ')
  return (text[0].toUpperCase() + text.slice(1)).replace(/\b(po|id)\b/gi, m => m.toUpperCase())
}
export const money = value => value == null ? '–' : Number(value).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
export const signed = value => value == null ? '–' : (value > 0 ? '+' : '') + money(value)
export const rate = value => value == null ? '–' : `${Number(value)}%`
export const time = value => new Date(value).toLocaleString()

export function StatusBadge({ status }) {
  const { label, icon, tone } = STATUS[status] || { label: status, icon: '', tone: 'neutral' }
  return <span className={`badge ${tone}`}><span aria-hidden="true">{icon}</span>{label}</span>
}

export function Confidence({ value }) {
  const percent = Math.round(value * 100)
  const tone = percent >= 85 ? 'good' : percent >= 65 ? 'warning' : 'critical'
  return (
    <span className="confidence" title={percent >= 85 ? 'High' : percent >= 65 ? 'Medium' : 'Low: check this value'}>
      <span className="meter"><span className={tone} style={{ width: `${percent}%` }} /></span>{percent}%
    </span>
  )
}

export function Message({ error, children }) {
  return error || children ? <p className={error ? 'message error' : 'message'} role={error ? 'alert' : 'status'}>{error || children}</p> : null
}

/** Runs load() at the start and when it changes. An answer that arrives too late is ignored. */
export function useLoad(load) {
  const [state, setState] = useState({ data: null, error: null })
  const [round, setRound] = useState(0)
  useEffect(() => {
    let current = true
    load().then(data => current && setState({ data, error: null }), error => current && setState(old => ({ data: old.data, error: error.message })))
    return () => { current = false }
  }, [load, round])
  return { ...state, reload: useCallback(() => setRound(n => n + 1), []) }
}
