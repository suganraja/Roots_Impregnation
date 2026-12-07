import { useEffect, useMemo, useState } from 'react'
import { api } from '../api.jsx'
import { Banner } from '../components/ui.jsx'
import { PageHeader } from '../components/common.jsx'
import './MachineConnection.css'

const protocols = ['NOT_CONFIGURED', 'OPC_UA', 'MODBUS_TCP', 'MQTT', 'HTTP_API']
const blank = {
  id: 'MCH-001', name: '', location: '', controller_make: '',
  controller_model: '', protocol: 'NOT_CONFIGURED', endpoint: '',
  config: {}, is_active: true
}

export default function MachineConnection() {
  const [machines, setMachines] = useState([])
  const [form, setForm] = useState(blank)
  const [telemetry, setTelemetry] = useState([])
  const [logs, setLogs] = useState([])
  const [message, setMessage] = useState(null)
  const [testing, setTesting] = useState(false)
  const [saving, setSaving] = useState(false)
  const [loading, setLoading] = useState(true)
  const [search, setSearch] = useState('')
  const [filter, setFilter] = useState('ALL')
  const [selectedId, setSelectedId] = useState(null)

  const update = (key, value) => setForm(old => ({ ...old, [key]: value }))

  async function load() {
    const rows = await api('/api/machines')
    setMachines(rows)
    return rows
  }

  useEffect(() => {
    load()
      .catch(e => setMessage({ kind: 'error', text: e.message }))
      .finally(() => setLoading(false))
  }, [])

  async function select(id) {
    const machine = machines.find(x => x.id === id)
    if (!machine) return

    setSelectedId(id)
    setForm({ ...machine, endpoint: machine.endpoint || '' })
    setTelemetry([])
    setLogs([])

    try {
      const [t, l] = await Promise.all([
        api(`/api/machines/${encodeURIComponent(id)}/telemetry`),
        api(`/api/machines/${encodeURIComponent(id)}/logs`)
      ])
      setTelemetry(t)
      setLogs(l)
    } catch (e) {
      setMessage({ kind: 'error', text: `Unable to load machine history: ${e.message}` })
    }
  }

  function newMachine() {
    setSelectedId(null)
    setForm({ ...blank, config: {} })
    setTelemetry([])
    setLogs([])
    setMessage(null)
  }

  async function save() {
    if (!form.id.trim() || !form.name.trim()) {
      setMessage({ kind: 'error', text: 'Machine ID and Machine Name are required.' })
      return
    }

    setSaving(true)
    try {
      const payload = {
        name: form.name,
        location: form.location,
        controller_make: form.controller_make,
        controller_model: form.controller_model,
        protocol: form.protocol,
        endpoint: form.endpoint || null,
        config: form.config || {},
        is_active: form.is_active
      }

      await api(`/api/machines/${encodeURIComponent(form.id.trim())}`, {
        method: 'PUT',
        json: payload
      })

      setMessage({
        kind: 'ok',
        text: `${form.id} saved. No PLC connection is claimed until a real protocol adapter is configured.`
      })

      const rows = await load()
      const saved = rows.find(m => m.id === form.id.trim())
      if (saved) {
        setSelectedId(saved.id)
        setForm({ ...saved, endpoint: saved.endpoint || '' })
      }
    } catch (e) {
      setMessage({ kind: 'error', text: e.message })
    } finally {
      setSaving(false)
    }
  }

  async function test() {
    setTesting(true)
    setMessage({ kind: 'info', text: 'Checking configured machine connection...' })

    try {
      const result = await api(`/api/machines/${encodeURIComponent(form.id)}/test`, {
        method: 'POST'
      })

      setMessage({
        kind: result.ok ? 'ok' : 'info',
        text: result.message || `Connection test result: ${result.status || 'Unknown'}`
      })

      const rows = await load()
      const refreshed = rows.find(m => m.id === form.id)
      if (refreshed) setForm(old => ({ ...old, ...refreshed, endpoint: refreshed.endpoint || '' }))

      if (selectedId) {
        const [t, l] = await Promise.all([
          api(`/api/machines/${encodeURIComponent(form.id)}/telemetry`),
          api(`/api/machines/${encodeURIComponent(form.id)}/logs`)
        ])
        setTelemetry(t)
        setLogs(l)
      }
    } catch (e) {
      setMessage({ kind: 'error', text: e.message })
    } finally {
      setTesting(false)
    }
  }

  const onlineCount = machines.filter(m => m.status === 'ONLINE').length
  const disconnectedCount = machines.filter(m => m.status === 'DISCONNECTED').length
  const notConfiguredCount = machines.filter(m => m.status === 'NOT_CONFIGURED').length
  const activeCount = machines.filter(m => m.is_active).length

  const filteredMachines = useMemo(() => machines.filter(machine => {
    const query = `${machine.id} ${machine.name} ${machine.location || ''} ${machine.controller_make || ''}`.toLowerCase()
    const matchesSearch = query.includes(search.toLowerCase())
    const matchesFilter =
      filter === 'ALL' ||
      (filter === 'ONLINE' && machine.status === 'ONLINE') ||
      (filter === 'DISCONNECTED' && machine.status === 'DISCONNECTED') ||
      (filter === 'NOT_CONFIGURED' && machine.status === 'NOT_CONFIGURED')
    return matchesSearch && matchesFilter
  }), [machines, search, filter])

  return (
    <div className="machine-connection-page">
      <PageHeader title="Machine Connection" />

      {message && <div className="mc-global-message"><Banner kind={message.kind}>{message.text}</Banner></div>}

      <section className="mc-overview">
        <div className="mc-section-heading">
          <button type="button" className="mc-primary-button" onClick={newMachine}>
            <span>+</span> Register machine
          </button>
        </div>

        <div className="mc-stats-grid">
          <article className="mc-stat-card mc-stat-total">
            <span className="mc-stat-label">REGISTERED MACHINES</span>
            <strong>{machines.length}</strong>
            <span className="mc-stat-note">Total machine profiles</span>
          </article>
          <article className="mc-stat-card mc-stat-online">
            <span className="mc-stat-label">ONLINE</span>
            <strong>{onlineCount}</strong>
            <span className="mc-stat-note">Backend status: ONLINE</span>
          </article>
          <article className="mc-stat-card mc-stat-disconnected">
            <span className="mc-stat-label">DISCONNECTED</span>
            <strong>{disconnectedCount}</strong>
            <span className="mc-stat-note">Communication unavailable</span>
          </article>
          <article className="mc-stat-card mc-stat-unconfigured">
            <span className="mc-stat-label">NOT CONFIGURED</span>
            <strong>{notConfiguredCount}</strong>
            <span className="mc-stat-note">Protocol or endpoint missing</span>
          </article>
        </div>

      </section>

      <div className="mc-workspace">
        <section className="mc-registry-panel">
          <div className="mc-panel-heading">
            <div>
              <span className="mc-eyebrow">ASSET DIRECTORY</span>
              <h2>Registered machines</h2>
            </div>
            <span className="mc-count-chip">{machines.length} records</span>
          </div>

          <div className="mc-search">

            <input value={search} onChange={e => setSearch(e.target.value)} placeholder="Search machine ID, name or location..." aria-label="Search machines" />
            {search && <button type="button" onClick={() => setSearch('')}>X</button>}
          </div>

          <div className="mc-filter-list">
            {[['ALL', 'All'], ['ONLINE', 'Online'], ['DISCONNECTED', 'Disconnected'], ['NOT_CONFIGURED', 'Not configured']].map(([value, label]) => (
              <button type="button" key={value} className={filter === value ? 'mc-filter-active' : ''} onClick={() => setFilter(value)}>{label}</button>
            ))}
          </div>

          <div className="mc-machine-list">
            {loading ? (
              <div className="mc-list-empty">Loading machine records...</div>
            ) : filteredMachines.length === 0 ? (
              <div className="mc-list-empty">No machines found</div>
            ) : filteredMachines.map(machine => (
              <button type="button" key={machine.id} className={`mc-machine-item ${selectedId === machine.id ? 'mc-machine-selected' : ''}`} onClick={() => select(machine.id)}>
                <span className="mc-machine-icon">M</span>
                <span className="mc-machine-details">
                  <strong>{machine.name || machine.id}</strong>
                  <small>{machine.id} | {machine.location || 'Location not set'}</small>
                  <small>{machine.protocol || 'NOT_CONFIGURED'}</small>
                </span>
                <span className={`mc-status-badge mc-status-${(machine.status || 'NOT_CONFIGURED').toLowerCase()}`}>
                  <i />{machine.status || 'NOT_CONFIGURED'}
                </span>
              </button>
            ))}
          </div>



          <div className="mc-data-section mc-logs-section">
            <div className="mc-data-heading">
              <div><span className="mc-eyebrow">AUDIT TRAIL</span><h3>Connection logs</h3></div>
              <span className="mc-count-chip">Latest {Math.min(logs.length, 10)}</span>
            </div>
            {logs.length ? (
              <div className="mc-log-list">
                {logs.slice(0, 10).map((log, index) => (
                  <div className="mc-log-item" key={`${log.created_at}-${index}`}>
                    <span className={`mc-log-level mc-log-${(log.level || 'INFO').toLowerCase()}`}>{log.level}</span>
                    <div className="mc-log-content">
                      <strong>{log.event}</strong>
                      <p>{log.message}</p>
                      <small>{log.created_at ? new Date(log.created_at).toLocaleString() : 'Time unavailable'}</small>
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <div className="mc-data-empty mc-log-empty">
                <strong>No connection logs available</strong>
                <p>Select a registered machine to view its recorded connection history.</p>
              </div>
            )}
          </div>
        </section>

        <section className="mc-details-panel">
          <div className="mc-panel-heading mc-profile-heading">
            <div>
              <span className="mc-eyebrow">MACHINE CONFIGURATION</span>
              <h2>{selectedId ? 'Machine profile' : 'Register machine'}</h2>
              <p>{selectedId ? `Editing ${selectedId}` : 'Create or update a machine record'}</p>
            </div>
            <span className={`mc-active-badge ${form.is_active ? 'mc-active' : 'mc-inactive'}`}>
              <i />{form.is_active ? 'ACTIVE PROFILE' : 'INACTIVE PROFILE'}
            </span>
          </div>

          <div className="mc-form-section">
            <div className="mc-form-section-title">
              <span className="mc-section-number">01</span>
              <div><strong>Machine identity</strong><small>Basic asset registration details</small></div>
            </div>
            <div className="mc-form-grid">
              <label className="mc-field">
                <span>MACHINE ID <b>*</b></span>
                <input value={form.id} onChange={e => update('id', e.target.value)} placeholder="MCH-001" maxLength={40} />
              </label>
              <label className="mc-field">
                <span>MACHINE NAME <b>*</b></span>
                <input value={form.name} onChange={e => update('name', e.target.value)} placeholder="Resin Impregnation Machine" maxLength={120} />
              </label>
              <label className="mc-field mc-field-full">
                <span>LOCATION / PRODUCTION AREA</span>
                <input value={form.location || ''} onChange={e => update('location', e.target.value)} placeholder="e.g. Impregnation Section" />
              </label>
            </div>
          </div>

          <div className="mc-form-section">
            <div className="mc-form-section-title">
              <span className="mc-section-number">02</span>
              <div><strong>Controller details</strong><small>PLC or industrial controller identification</small></div>
            </div>
            <div className="mc-form-grid">
              <label className="mc-field">
                <span>CONTROLLER MAKE</span>
                <input value={form.controller_make || ''} onChange={e => update('controller_make', e.target.value)} placeholder="Manufacturer / Unknown" />
              </label>
              <label className="mc-field">
                <span>CONTROLLER MODEL</span>
                <input value={form.controller_model || ''} onChange={e => update('controller_model', e.target.value)} placeholder="Controller model" />
              </label>
              <label className="mc-field mc-field-full">
                <span>COMMUNICATION PROTOCOL</span>
                <select value={form.protocol || 'NOT_CONFIGURED'} onChange={e => update('protocol', e.target.value)}>
                  {protocols.map(protocol => <option key={protocol} value={protocol}>{protocol.replaceAll('_', ' ')}</option>)}
                </select>
              </label>
              <label className="mc-field mc-field-full">
                <span>ENDPOINT / HOST</span>
                <input value={form.endpoint || ''} onChange={e => update('endpoint', e.target.value)} placeholder="IP:port / OPC UA endpoint / API base URL" />
                <small>Do not enter passwords or API secrets in this field.</small>
              </label>
            </div>
          </div>

          <div className="mc-form-footer">
            <label className="mc-toggle">
              <input type="checkbox" checked={!!form.is_active} onChange={e => update('is_active', e.target.checked)} />
              <span className="mc-toggle-track" />
              <span><strong>Machine active</strong><small>Include this profile as an active machine record</small></span>
            </label>
            <div className="mc-form-actions">
              <button type="button" className="mc-secondary-button" onClick={newMachine}>New profile</button>
              <button type="button" className="mc-primary-button" onClick={save} disabled={saving || !form.id.trim() || !form.name.trim()}>
                {saving ? 'Saving...' : 'Save machine'}
              </button>
            </div>
          </div>

          <div className="mc-connection-panel">
            <div>
              <span className="mc-eyebrow">COMMUNICATION VERIFICATION</span>
              <strong>Connection test</strong>
              <p>Run the backend connection check for the selected machine profile.</p>
            </div>
            <button type="button" className="mc-test-button" onClick={test} disabled={!machines.some(m => m.id === form.id) || testing}>
              {testing ? 'Checking...' : 'Test connection'}
            </button>
          </div>

          <div className="mc-data-section">
            <div className="mc-data-heading">
              <div><span className="mc-eyebrow">MACHINE DATA</span><h3>Latest telemetry</h3></div>
              <span className="mc-count-chip">{telemetry.length} records</span>
            </div>
            {telemetry.length ? (
              <div className="mc-table-wrap">
                <table className="mc-table">
                  <thead><tr><th>Parameter</th><th>Value</th><th>Quality</th><th>Received</th></tr></thead>
                  <tbody>{telemetry.map((item, index) => (
                    <tr key={`${item.parameter}-${item.received_at}-${index}`}>
                      <td>{item.parameter}</td>
                      <td className="mc-value-cell">{item.value} {item.unit}</td>
                      <td><span className="mc-quality-badge">{item.quality}</span></td>
                      <td>{item.received_at ? new Date(item.received_at).toLocaleString() : '-'}</td>
                    </tr>
                  ))}</tbody>
                </table>
              </div>
            ) : (
              <div className="mc-data-empty">
                <span className="mc-empty-symbol"></span>
                <strong>No telemetry records available</strong>
                <p>Telemetry appears when records are received.</p>
              </div>
            )}
          </div>

        </section>
      </div>

      <section className="mc-info-panel">
        <span className="mc-info-icon">i</span>
        <div>
          <strong>PLC adapter not installed</strong>
          <p>Saving a profile does not establish a live connection. Only actual backend telemetry and logs are shown.</p>
        </div>
      </section>
    </div>
  )
}
