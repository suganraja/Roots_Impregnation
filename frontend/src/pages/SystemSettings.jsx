/* System Settings (SUPER_ADMIN). Centralized configuration hub reusing real backend APIs and existing modules.
   Secrets, camera credentials, and PLC credentials are never exposed or modified here. */
import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  Activity,
  BarChart3,
  BellRing,
  Camera,
  Clock3,
  Cpu,
  Database,
  ExternalLink,
  Image as ImageIcon,
  Layers,
  Search,
  Settings,
  ShieldCheck,
  Sliders,
  Sparkles,
} from 'lucide-react'
import { api } from '../api.jsx'
import { Banner } from '../components/ui.jsx'
import { Loading, PageHeader, useToast } from '../components/common.jsx'

const SECTION_META = [
  {
    id: 'general',
    title: 'General Settings',
    description: 'Plant identity and global system name used across reports.',
    icon: Settings,
    settingsGroup: 'Application',
  },
  {
    id: 'app-preferences',
    title: 'Application Preferences',
    description: 'Operator interface and sidebar layout preferences (stored per browser session).',
    icon: Sliders,
  },
  {
    id: 'camera',
    title: 'Camera Settings',
    description: 'Configured factory cameras (CAM-01 to CAM-05). Credentials and RTSP URLs are managed in Camera Management.',
    icon: Camera,
    linkTo: '/camera',
    linkLabel: 'Open Camera Management',
  },
  {
    id: 'ai-model',
    title: 'AI Model Settings',
    description: 'YOLO model runtime status and loaded class definitions.',
    icon: Sparkles,
  },
  {
    id: 'ai-thresholds',
    title: 'AI Detection Thresholds',
    description: 'Industrial confirmation thresholds enforced by the backend AI pipeline.',
    icon: Sliders,
  },
  {
    id: 'basket-tracking',
    title: 'Basket Tracking Settings',
    description: 'Z1 LIFO ordering, identity persistence, and route tracking rules.',
    icon: Activity,
  },
  {
    id: 'zone-tank',
    title: 'Zone & Tank Settings',
    description: 'Seven-zone camera mapping, capacities (Z1=2, Z2–Z7=1), and water-monitored tanks (Z1, Z4, Z5, Z6, Z7).',
    icon: Layers,
    linkTo: '/zones',
    linkLabel: 'Open Zone & Tank Setup',
  },
  {
    id: 'machine-plc',
    title: 'Machine & PLC Settings',
    description: 'Machine communication staleness threshold and configured PLC/controller profiles.',
    icon: Cpu,
    settingsGroup: 'Connectivity',
    linkTo: '/machines',
    linkLabel: 'Open Machine Connection',
  },
  {
    id: 'shift',
    title: 'Shift Configuration',
    description: 'Configured production shifts and handover schedules.',
    icon: Clock3,
    linkTo: '/shifts',
    linkLabel: 'Open Shift Management',
  },
  {
    id: 'notification',
    title: 'Notification Settings',
    description: 'In-app notification generation and anomaly alerting.',
    icon: BellRing,
    settingsGroup: 'Notification',
  },
  {
    id: 'security',
    title: 'Security & Session Settings',
    description: 'Session lifetime and login lockout thresholds.',
    icon: ShieldCheck,
    settingsGroup: 'Security',
  },
  {
    id: 'image-evidence',
    title: 'Image Evidence Settings',
    description: 'Original-frame Entry/Exit HD capture policy and frame quality checks.',
    icon: ImageIcon,
    linkTo: '/basket-evidence',
    linkLabel: 'Open Basket Image Capture',
  },
  {
    id: 'report-config',
    title: 'Report Configuration',
    description: 'Production report generation, backup retention policy, and data recovery.',
    icon: BarChart3,
    settingsGroup: 'Backup',
    linkTo: '/backup',
    linkLabel: 'Open Data Backup & Recovery',
  },
]

function StatusBadge({ label, tone = 'neutral' }) {
  const styles = {
    ok: 'border-emerald-200 bg-emerald-50 text-emerald-800',
    warn: 'border-amber-200 bg-amber-50 text-amber-800',
    neutral: 'border-slate-200 bg-slate-100 text-slate-700',
  }
  return (
    <span className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-semibold ${styles[tone] || styles.neutral}`}>
      {label}
    </span>
  )
}

export default function SystemSettings() {
  const [toast, show] = useToast()
  const [items, setItems] = useState(null)
  const [vals, setVals] = useState({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [query, setQuery] = useState('')

  const [cameras, setCameras] = useState({ data: null, error: null })
  const [health, setHealth] = useState({ data: null, error: null })
  const [machines, setMachines] = useState({ data: null, error: null })
  const [shifts, setShifts] = useState({ data: null, error: null })

  const loadSettings = useCallback(() => {
    api('/api/settings')
      .then((d) => {
        const list = d?.settings || []
        setItems(list)
        setVals(Object.fromEntries(list.map((s) => [s.key, s.value])))
        setError(null)
      })
      .catch((e) => setError(e?.message || 'Unable to load system settings'))
  }, [])

  const loadSummaries = useCallback(() => {
    api('/api/cameras')
      .then((d) => setCameras({ data: Array.isArray(d) ? d : (d?.cameras || []), error: null }))
      .catch((e) => setCameras({ data: null, error: e?.message || 'Unavailable' }))

    api('/api/health')
      .then((d) => setHealth({ data: d || null, error: null }))
      .catch((e) => setHealth({ data: null, error: e?.message || 'Unavailable' }))

    api('/api/machines')
      .then((d) => setMachines({ data: Array.isArray(d) ? d : (d?.machines || []), error: null }))
      .catch((e) => setMachines({ data: null, error: e?.message || 'Unavailable' }))

    api('/api/shifts')
      .then((d) => setShifts({ data: Array.isArray(d) ? d : (d?.shifts || []), error: null }))
      .catch((e) => setShifts({ data: null, error: e?.message || 'Unavailable' }))
  }, [])

  useEffect(() => {
    loadSettings()
    loadSummaries()
  }, [loadSettings, loadSummaries])

  const hasChanges = useMemo(() => {
    if (!items) return false
    return items.some((s) => vals[s.key] !== s.value)
  }, [items, vals])

  const cancelChanges = () => {
    if (!items) return
    setVals(Object.fromEntries(items.map((s) => [s.key, s.value])))
    show('info', 'Unsaved changes reverted')
  }

  const save = async (e) => {
    e.preventDefault()
    if (!items) return
    const changed = Object.fromEntries(
      items.filter((s) => vals[s.key] !== s.value).map((s) => [s.key, vals[s.key]]),
    )
    if (!Object.keys(changed).length) {
      show('info', 'Nothing changed')
      return
    }
    setBusy(true)
    try {
      await api('/api/settings', { method: 'PUT', json: { values: changed } })
      show('ok', 'Settings saved')
      loadSettings()
    } catch (err) {
      show('error', err?.message || 'Failed to save settings')
    } finally {
      setBusy(false)
    }
  }

  const normalizedQuery = query.trim().toLowerCase()

  const filteredSections = useMemo(() => {
    if (!normalizedQuery) return SECTION_META
    return SECTION_META.filter((sec) => {
      const groupSettings = (items || []).filter((s) => s.group === sec.settingsGroup)
      const haystack = [
        sec.title,
        sec.description,
        ...groupSettings.map((s) => `${s.label} ${s.key}`),
      ]
        .join(' ')
        .toLowerCase()
      return haystack.includes(normalizedQuery)
    })
  }, [items, normalizedQuery])

  const renderSettingsFields = (groupName) => {
    if (!items) return null
    const groupItems = items.filter((s) => s.group === groupName)
    if (!groupItems.length) {
      return <p className="text-sm text-slate-500">No configurable fields available in this category.</p>
    }
    return (
      <div className="grid gap-4 md:grid-cols-2">
        {groupItems.map((s) => (
          <div key={s.key}>
            <label className="label" htmlFor={s.key}>{s.label}</label>
            {s.type === 'bool' ? (
              <label className="mt-1 flex items-center gap-2 text-sm text-slate-700">
                <input
                  id={s.key}
                  type="checkbox"
                  checked={!!vals[s.key]}
                  onChange={(e) => setVals({ ...vals, [s.key]: e.target.checked })}
                />
                Enabled
              </label>
            ) : s.type === 'int' ? (
              <input
                id={s.key}
                type="number"
                className="input w-full"
                min={s.min}
                max={s.max}
                value={vals[s.key] ?? ''}
                onChange={(e) => setVals({ ...vals, [s.key]: e.target.value === '' ? '' : Number(e.target.value) })}
              />
            ) : (
              <input
                id={s.key}
                className="input w-full"
                maxLength={s.max}
                value={vals[s.key] ?? ''}
                onChange={(e) => setVals({ ...vals, [s.key]: e.target.value })}
              />
            )}
            {s.type === 'int' && (
              <p className="mt-1 text-xs text-slate-400">
                Allowed {s.min} - {s.max} (default {s.default})
              </p>
            )}
          </div>
        ))}
      </div>
    )
  }

  const getSectionBadge = (sec) => {
    if (sec.id === 'camera') {
      if (cameras.error) return <StatusBadge label="Unavailable" tone="warn" />
      if (cameras.data) return <StatusBadge label={`${cameras.data.length} Camera(s)`} tone="ok" />
      return <StatusBadge label="Loading..." />
    }
    if (sec.id === 'ai-model') {
      if (health.error) return <StatusBadge label="Unavailable" tone="warn" />
      if (health.data) {
        return health.data.model_loaded
          ? <StatusBadge label="Model Loaded" tone="ok" />
          : <StatusBadge label="Standby / Not Loaded" tone="warn" />
      }
      return <StatusBadge label="Loading..." />
    }
    if (['ai-thresholds', 'basket-tracking', 'zone-tank', 'image-evidence', 'app-preferences'].includes(sec.id)) {
      return <StatusBadge label="Backend-Managed" tone="neutral" />
    }
    if (sec.id === 'machine-plc') {
      if (machines.error) return <StatusBadge label="Unavailable" tone="warn" />
      if (machines.data) {
        return machines.data.length > 0
          ? <StatusBadge label={`${machines.data.length} Profile(s)`} tone="ok" />
          : <StatusBadge label="Not Configured" tone="neutral" />
      }
      return <StatusBadge label="Loading..." />
    }
    if (sec.id === 'shift') {
      if (shifts.error) return <StatusBadge label="Unavailable" tone="warn" />
      if (shifts.data) {
        return shifts.data.length > 0
          ? <StatusBadge label={`${shifts.data.length} Shift(s)`} tone="ok" />
          : <StatusBadge label="Not Configured" tone="neutral" />
      }
      return <StatusBadge label="Loading..." />
    }
    return <StatusBadge label="Configured" tone="ok" />
  }

  return (
    <div className="space-y-5">
      {toast}
      <PageHeader
        eyebrow="RCPL INDUSTRIAL MONITOR / SUPER ADMIN"
        title="System Settings"
        subtitle="Centralized plant, application, camera, AI model, tracking, zone/tank, machine/PLC, shift, notification, security, evidence and report configuration."
      />

      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="relative min-w-[240px] flex-1">
          <Search size={16} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
          <input
            type="search"
            aria-label="Search settings"
            className="input w-full pl-9"
            placeholder="Search settings categories or options..."
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>
        <div className="flex items-center gap-2 text-xs text-slate-500">
          <span>Showing {filteredSections.length} of {SECTION_META.length} categories</span>
        </div>
      </div>

      {error && (
        <Banner kind="error">
          {error}{' '}
          <button type="button" className="btn btn-ghost !py-1" onClick={loadSettings}>
            Retry
          </button>
        </Banner>
      )}

      {!items ? (
        error ? null : <Loading />
      ) : (
        <form onSubmit={save} className="space-y-5">
          {filteredSections.length === 0 ? (
            <div className="card p-6 text-center text-sm text-slate-500">
              No settings categories match &ldquo;{query}&rdquo;.
            </div>
          ) : (
            <div className="space-y-5">
              {filteredSections.map((sec) => {
                const Icon = sec.icon
                return (
                  <section key={sec.id} className="card p-5" aria-labelledby={`settings-heading-${sec.id}`}>
                    <div className="mb-4 flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 pb-3">
                      <div className="flex items-start gap-3">
                        <span className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-[#FFF3EB] text-[#FC5C02]">
                          <Icon size={18} />
                        </span>
                        <div>
                          <div className="flex flex-wrap items-center gap-2">
                            <h2 id={`settings-heading-${sec.id}`} className="text-base font-semibold text-[#171717]">
                              {sec.title}
                            </h2>
                            {getSectionBadge(sec)}
                          </div>
                          <p className="mt-0.5 text-xs text-slate-500">{sec.description}</p>
                        </div>
                      </div>
                      {sec.linkTo && (
                        <Link
                          to={sec.linkTo}
                          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:border-[#FC5C02] hover:text-[#FC5C02]"
                        >
                          {sec.linkLabel}
                          <ExternalLink size={13} />
                        </Link>
                      )}
                    </div>

                    <div className="space-y-4">
                      {sec.settingsGroup && renderSettingsFields(sec.settingsGroup)}

                      {sec.id === 'app-preferences' && (
                        <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">
                          Sidebar expand/collapse preference is persisted locally per browser (`rcpl.sidebar.expanded`). Manual toggle controls sidebar state without hover auto-collapse.
                        </div>
                      )}

                      {sec.id === 'camera' && (
                        <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">
                          {cameras.error ? (
                            <span>Camera summary unavailable: {cameras.error}</span>
                          ) : cameras.data ? (
                            <span>
                              {cameras.data.length} configured camera(s). Camera IP/RTSP credentials and stream testing are managed exclusively in Camera Management.
                            </span>
                          ) : (
                            <span>Loading camera summary...</span>
                          )}
                        </div>
                      )}

                      {sec.id === 'ai-model' && (
                        <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">
                          {health.error ? (
                            <span>AI runtime status unavailable: {health.error}</span>
                          ) : health.data ? (
                            <div className="space-y-1">
                              <div>
                                <strong>Runtime Status:</strong> {health.data.model_loaded ? 'Loaded and active' : 'Standby / Not loaded'}
                              </div>
                              <div>
                                <strong>Active Classes:</strong> loaded_basket, empty_basket (crane_hook ignored for movement events).
                              </div>
                            </div>
                          ) : (
                            <span>Loading AI runtime status...</span>
                          )}
                        </div>
                      )}

                      {sec.id === 'ai-thresholds' && (
                        <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">
                          Confidence threshold: 0.35 · Entry fraction: 0.80 · Exit fraction: 0.03 · Entry confidence: 0.80 · Stable class: 3 frames / 2 seconds (read-only industrial defaults).
                        </div>
                      )}

                      {sec.id === 'basket-tracking' && (
                        <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">
                          Z1 LIFO enforcement active (`VIP_LIFO_ORDER_NOT_SATISFIED`, `TARGET_ZONE_FULL`). Unresolved identities are held without automatic merging.
                        </div>
                      )}

                      {sec.id === 'zone-tank' && (
                        <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">
                          7 process zones (Z1=2 capacity, Z2–Z7=1 capacity). Water lifecycle monitoring covers Z1, Z4, Z5, Z6, Z7; Z2 &amp; Z3 remain active in basket AI tracking only.
                        </div>
                      )}

                      {sec.id === 'machine-plc' && (
                        <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">
                          {machines.error ? (
                            <span>Machine profile summary unavailable: {machines.error}</span>
                          ) : machines.data ? (
                            machines.data.length > 0 ? (
                              <span>
                                {machines.data.length} machine/PLC profile(s) registered. Edit protocol endpoints and test connections in Machine Connection.
                              </span>
                            ) : (
                              <span>No machine/PLC profiles configured yet. Use Machine Connection to add a verified controller profile.</span>
                            )
                          ) : (
                            <span>Loading machine profiles...</span>
                          )}
                        </div>
                      )}

                      {sec.id === 'shift' && (
                        <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">
                          {shifts.error ? (
                            <span>Shift summary unavailable: {shifts.error}</span>
                          ) : shifts.data ? (
                            shifts.data.length > 0 ? (
                              <span>
                                {shifts.data.length} shift(s) configured ({shifts.data.map((s) => s.name).join(', ')}). Manage shift timings and handovers in Shift Management.
                              </span>
                            ) : (
                              <span>No shifts configured yet. Open Shift Management to configure production shifts.</span>
                            )
                          ) : (
                            <span>Loading shift summary...</span>
                          )}
                        </div>
                      )}

                      {sec.id === 'image-evidence' && (
                        <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">
                          Original-resolution camera frames captured exclusively on confirmed ZONE_ENTER and ZONE_EXIT events with blur/exposure/visibility validation.
                        </div>
                      )}
                    </div>
                  </section>
                )
              })}
            </div>
          )}

          <div className="sticky bottom-3 flex flex-wrap items-center justify-end gap-3 rounded-xl border border-slate-200 bg-white/95 p-4 shadow-md backdrop-blur">
            <button
              type="button"
              className="btn btn-ghost"
              disabled={busy || !hasChanges}
              onClick={cancelChanges}
            >
              Cancel
            </button>
            <button
              type="submit"
              className="btn btn-primary"
              disabled={busy || !hasChanges}
            >
              {busy ? 'Saving...' : 'Save settings'}
            </button>
          </div>
        </form>
      )}
    </div>
  )
}
