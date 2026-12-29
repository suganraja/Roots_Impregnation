import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

let mockUser = { username: 'superadmin', role: 'SUPER_ADMIN' }

vi.mock('./api.jsx', async (importOriginal) => {
  const actual = await importOriginal()
  return {
    ...actual,
    api: vi.fn(async () => ({})),
    AuthProvider: ({ children }) => children,
    LiveProvider: ({ children }) => children,
    useAuth: () => ({ user: mockUser, loading: false, logout: vi.fn(), login: vi.fn(), retrySession: vi.fn() }),
    useLive: () => ({ connected: true, sessions: {}, subscribe: () => () => {} }),
    usePoll: (_fn, _ms, _deps, key) => {
      if (key === 'notifications:unread-count') return [{ unread_count: 3 }, null, vi.fn()]
      return [null, null, vi.fn()]
    },
  }
})

import { Sidebar, Shell, navigation, administrationItems } from './App.jsx'
import UserAdminLogs from './pages/UserAdminLogs.jsx'
import Help from './pages/Help.jsx'

function renderSidebar({ role = 'SUPER_ADMIN', expanded = true, path = '/' } = {}) {
  mockUser = { username: role.toLowerCase(), role }
  return renderToStaticMarkup(
    createElement(
      MemoryRouter,
      { initialEntries: [path] },
      createElement(Sidebar, { expanded, onToggleExpand: vi.fn(), onNavigate: vi.fn() }),
    ),
  )
}

describe('Restructured Sidebar', () => {
  it('defines the exact 9 MAIN MENU items and 3 MANAGEMENT items + Administration group', () => {
    expect(navigation[0].title).toBe('MAIN MENU')
    expect(navigation[0].items.map((i) => i.label)).toEqual([
      'Dashboard',
      'AI Process Dashboard',
      'Video Analysis',
      'Camera Management',
      'Zone & Tank Setup',
      'Batch Management',
      'Basket Image Capture',
      'Notification',
      'Digital Log Sheet',
    ])
    expect(navigation[1].title).toBe('MANAGEMENT')
    expect(navigation[1].items.map((i) => i.label)).toEqual([
      'Reports & Analytics',
      'User Management',
      'System Settings',
    ])
    expect(administrationItems.map((i) => i.label)).toEqual([
      'Admin Management',
      'User & Admin Logs',
      'Audit Logs',
      'Password Recovery Requests',
      'Data Backup & Recovery',
    ])
  })

  it('renders SUPER_ADMIN expanded sidebar with white/orange industrial design, bottom items, and no removed entries', () => {
    const html = renderSidebar({ role: 'SUPER_ADMIN', expanded: true, path: '/admins' })
    expect(html).toContain('RCPL')
    expect(html).toContain('Impregnation Control System')
    expect(html).toContain('MAIN MENU')
    expect(html).toContain('MANAGEMENT')
    expect(html).toContain('Administration')
    // Administration auto-expands when an admin route (/admins) is active
    expect(html).toContain('Admin Management')
    expect(html).toContain('User &amp; Admin Logs')
    expect(html).toContain('Audit Logs')
    expect(html).toContain('Password Recovery Requests')
    expect(html).toContain('Data Backup &amp; Recovery')
    expect(html).not.toContain('Alerts &amp; Anomalies')
    // Active item has orange indicator class
    expect(html).toContain('sidebar-link-active')
    // Bottom sidebar has single Live Connection, Profile, Help & Support, Logout
    expect(html.match(/Live Connection/g)?.length).toBe(1)
    expect(html).toContain('Profile')
    expect(html).toContain('Help &amp; Support')
    expect(html).toContain('Logout')
    // Removed standalone sidebar items
    expect(html).not.toContain('Global Identity Reviews')
    expect(html).not.toContain('User Manual')
    expect(html).not.toContain('Machine Connection')
    expect(html).not.toContain('Shift Management')
  })

  it('renders collapsed sidebar with tooltips and expand toggle button', () => {
    const html = renderSidebar({ role: 'SUPER_ADMIN', expanded: false, path: '/' })
    expect(html).toContain('aria-label="Expand sidebar"')
    expect(html).toContain('aria-expanded="false"')
    expect(html).toContain('title="Dashboard"')
    expect(html).toContain('title="Administration"')
    expect(html).toContain('title="Live Connection (Online)"')
    expect(html).toContain('title="Profile"')
    expect(html).toContain('title="Help &amp; Support"')
    expect(html).toContain('title="Logout"')
  })

  it('enforces RBAC visibility for USER (Operator) and ADMIN roles', () => {
    const userHtml = renderSidebar({ role: 'USER', expanded: true, path: '/' })
    expect(userHtml).toContain('Dashboard')
    expect(userHtml).toContain('AI Process Dashboard')
    expect(userHtml).not.toContain('Process Monitoring')
    expect(userHtml).toContain('Basket Image Capture')
    expect(userHtml).toContain('Digital Log Sheet')
    expect(userHtml).toContain('Notification')
    expect(userHtml).not.toContain('Alerts &amp; Anomalies')
    expect(userHtml).toContain('Reports &amp; Analytics')
    expect(userHtml).not.toContain('Video Analysis')
    expect(userHtml).not.toContain('Camera Management')
    expect(userHtml).not.toContain('User Management')
    expect(userHtml).not.toContain('System Settings')
    expect(userHtml).not.toContain('Administration')

    const adminHtml = renderSidebar({ role: 'ADMIN', expanded: true, path: '/logs' })
    expect(adminHtml).toContain('Video Analysis')
    expect(adminHtml).toContain('Camera Management')
    expect(adminHtml).toContain('User Management')
    expect(adminHtml).toContain('Administration')
    expect(adminHtml).toContain('User &amp; Admin Logs')
    expect(adminHtml).toContain('Password Recovery Requests')
    expect(adminHtml).not.toContain('Notification Center')
    expect(adminHtml).not.toContain('System Settings')
    expect(adminHtml).not.toContain('Admin Management')
    expect(adminHtml).not.toContain('Audit Logs')
    expect(adminHtml).not.toContain('Data Backup &amp; Recovery')
  })

  it('renders UserAdminLogs tabs according to role and integrates User Manual in Help', () => {
    mockUser = { username: 'admin', role: 'ADMIN' }
    const adminLogsHtml = renderToStaticMarkup(createElement(UserAdminLogs))
    expect(adminLogsHtml).toContain('User &amp; Admin Logs')
    expect(adminLogsHtml).toContain('>User Log</button>')
    expect(adminLogsHtml).not.toContain('>Admin Log</button>')

    mockUser = { username: 'superadmin', role: 'SUPER_ADMIN' }
    const superLogsHtml = renderToStaticMarkup(createElement(UserAdminLogs))
    expect(superLogsHtml).toContain('>User Log</button>')
    expect(superLogsHtml).toContain('>Admin Log</button>')

    const helpHtml = renderToStaticMarkup(createElement(Help))
    expect(helpHtml).toContain('Help &amp; Support Tickets')
    expect(helpHtml).toContain('User Manual')
  })

  it('renders the unified 3-row #111111 header with logo, clock, live status, and dynamic title across all 28 application routes', () => {
    mockUser = { username: 'superadmin', role: 'SUPER_ADMIN' }
    const routeExpectations = [
      ['/', 'RCPL GLOBAL LIVE'],
      ['/digital-dashboard', 'Digital Log Sheet'],
      ['/live', 'AI Process Dashboard'],
      ['/camera', 'Camera Management'],
      ['/machines', 'Machine Connection'],
      ['/manual', 'User Manual'],
      ['/video', 'Video Analysis'],
      ['/zones', 'Zone &amp; Tank Setup'],
      ['/batches', 'Batch Management'],
      ['/basket-evidence', 'Basket Image Capture'],
      ['/process', 'Process Monitoring'],
      ['/alerts', 'Alerts &amp; Anomalies'],
      ['/reports', 'Reports &amp; Analytics'],
      ['/shifts', 'Shift Management'],
      ['/users', 'User Management'],
      ['/logs', 'User &amp; Admin Logs'],
      ['/user-log', 'User Log'],
      ['/admins', 'Admin Management'],
      ['/admin-log', 'Admin Log'],
      ['/recovery-requests', 'Password Recovery Requests'],
      ['/global-identity-reviews', 'Global Identity Reviews'],
      ['/settings', 'System Settings'],
      ['/audit', 'Audit Logs'],
      ['/backup', 'Data Backup &amp; Recovery'],
      ['/notifications', 'Notification Center'],
      ['/connection', 'Live Connection'],
      ['/help', 'Help &amp; Support'],
      ['/profile', 'Profile'],
    ]
    const clockRegex = /data-testid="global-header-clock"[^>]*>.*?<span>(\d{2}-\d{2}-\d{4} \d{2}:\d{2}:\d{2})<\/span>/
    for (const [route, expectedTitle] of routeExpectations) {
      const html = renderToStaticMarkup(
        createElement(MemoryRouter, { initialEntries: [route] }, createElement(Shell)),
      )
      expect(html.match(/data-testid="unified-global-header"/g)?.length).toBe(1)
      expect(html).toContain('bg-[#171717]')
      expect(html).toContain('rcpl-topbar-frame')
      expect(html).toContain('rcpl-sidebar-logo mx-auto h-auto w-[46%] max-w-none rounded-lg bg-white p-1.5 object-contain shadow-sm')
      const headerHtml = html.match(/<header[^>]*data-testid="unified-global-header"[\s\S]*?<\/header>/)?.[0] || ''
      expect(headerHtml).not.toContain('RCPL IMPREGNATION MONITOR')
      expect(headerHtml).not.toContain('Roots Industries India Limited')
      expect(headerHtml).not.toContain('/roots-company-logo-removebg-preview.png')
      expect(headerHtml).not.toContain('Live WS')
      expect(headerHtml).not.toContain('Backend OK')
      expect(headerHtml).not.toContain('Backend Error')
      expect(headerHtml).not.toContain('AI Ready')
      expect(headerHtml).not.toContain('AI Standby')
      expect(headerHtml).not.toContain('superadmin')
      expect(headerHtml).not.toContain('/notifications')
      expect(headerHtml).not.toContain('/profile')
      expect(headerHtml).toContain('data-testid="global-header-icon"')
      expect(headerHtml).toContain('data-testid="global-system-status"')
      expect(headerHtml).toContain('data-testid="global-header-description"')
      expect(html.match(/data-testid="global-header-clock"/g)?.length).toBe(1)
      expect(html).toMatch(clockRegex)
      expect(headerHtml).toContain(`<h1 class="truncate text-base font-bold tracking-tight text-white md:text-lg">${expectedTitle}</h1>`)
    }
  })
})
