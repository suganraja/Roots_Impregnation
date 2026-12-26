import { useState } from 'react'
import { useAuth } from '../api.jsx'
import { PageHeader } from '../components/common.jsx'
import ActivityLog from './ActivityLog.jsx'

export default function UserAdminLogs({ initialTab = 'users' }) {
  const { user } = useAuth()
  const isSuperAdmin = user?.role === 'SUPER_ADMIN'
  const [tab, setTab] = useState(initialTab === 'admins' && isSuperAdmin ? 'admins' : 'users')

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="RCPL INDUSTRIAL MONITOR / ADMINISTRATION"
        title="User & Admin Logs"
        subtitle="Combined activity history for user and administrator accounts."
      />

      <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-3" role="tablist" aria-label="Log type">
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'users'}
          onClick={() => setTab('users')}
          className={`rounded-lg px-4 py-2 text-sm font-semibold transition-colors ${
            tab === 'users'
              ? 'bg-[#FC5C02] text-white'
              : 'border border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
          }`}
        >
          User Log
        </button>

        {isSuperAdmin && (
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'admins'}
            onClick={() => setTab('admins')}
            className={`rounded-lg px-4 py-2 text-sm font-semibold transition-colors ${
              tab === 'admins'
                ? 'bg-[#FC5C02] text-white'
                : 'border border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
            }`}
          >
            Admin Log
          </button>
        )}
      </div>

      {tab === 'admins' && isSuperAdmin ? (
        <ActivityLog
          endpoint="/api/logs/admins"
          title="Admin Log"
          description="Monitor recorded activities performed by Admin accounts."
          accessLabel="SUPER ADMIN ACCESS"
        />
      ) : (
        <ActivityLog
          endpoint="/api/logs/users"
          title="User Log"
          description="Monitor recorded activities performed by user accounts."
          accessLabel="ADMIN / SUPER ADMIN ACCESS"
        />
      )}
    </div>
  )
}
