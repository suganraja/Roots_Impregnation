import { createElement } from 'react'

export {
  Activity,
  AlertTriangle,
  ArrowUpRight,
  BarChart3,
  Bell,
  BellRing,
  BookOpen,
  Boxes,
  BrainCircuit,
  CalendarDays,
  Camera,
  ChartNoAxesCombined,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  ClipboardCheck,
  Clock3,
  Cpu,
  Database,
  Droplets,
  Eye,
  Factory,
  FileSpreadsheet,
  FileText,
  Filter,
  Gauge,
  Image as ImageIcon,
  ImagePlus,
  Layers,
  LayoutDashboard,
  LogOut,
  Menu,
  Package,
  Radio,
  RefreshCw,
  Route,
  ScanEye,
  Search,
  Settings,
  ShieldAlert,
  ShieldCheck,
  Timer,
  TrendingUp,
  UserCircle,
  Users,
  Video,
  Wrench,
  X,
} from 'lucide-react'

export function RcplTankIcon({ size = 20, className = '' }) {
  return createElement(
    'svg',
    { width: size, height: size, viewBox: '0 0 24 24', fill: 'none', className, 'aria-hidden': 'true' },
    createElement('rect', { x: 3, y: 5, width: 18, height: 14, rx: 2.5, stroke: 'currentColor', strokeWidth: 1.9 }),
    createElement('path', { d: 'M3 11.5C6 10.2 8.5 12.8 12 11.5C15.5 10.2 18 12.8 21 11.5', stroke: 'currentColor', strokeWidth: 1.7, strokeLinecap: 'round' }),
    createElement('path', { d: 'M7 19V21M17 19V21', stroke: 'currentColor', strokeWidth: 1.9, strokeLinecap: 'round' }),
  )
}

export function RcplBasketIcon({ size = 20, className = '' }) {
  return createElement(
    'svg',
    { width: size, height: size, viewBox: '0 0 24 24', fill: 'none', className, 'aria-hidden': 'true' },
    createElement('path', { d: 'M4 10H20L18.5 19H5.5L4 10Z', stroke: 'currentColor', strokeWidth: 1.9, strokeLinejoin: 'round' }),
    createElement('path', { d: 'M8 10L10.5 5M16 10L13.5 5', stroke: 'currentColor', strokeWidth: 1.9, strokeLinecap: 'round' }),
    createElement('path', { d: 'M9 13.5V16.5M12 13.5V16.5M15 13.5V16.5', stroke: 'currentColor', strokeWidth: 1.6, strokeLinecap: 'round' }),
  )
}

export function RcplWaterIcon({ size = 20, className = '' }) {
  return createElement(
    'svg',
    { width: size, height: size, viewBox: '0 0 24 24', fill: 'none', className, 'aria-hidden': 'true' },
    createElement('path', { d: 'M12 3.5C12 3.5 6 10.2 6 14.5C6 17.8 8.7 20.5 12 20.5C15.3 20.5 18 17.8 18 14.5C18 10.2 12 3.5 12 3.5Z', stroke: 'currentColor', strokeWidth: 1.9, strokeLinejoin: 'round' }),
    createElement('path', { d: 'M9.5 15.2C9.8 16.7 11 17.5 12.4 17.5', stroke: 'currentColor', strokeWidth: 1.6, strokeLinecap: 'round' }),
  )
}
