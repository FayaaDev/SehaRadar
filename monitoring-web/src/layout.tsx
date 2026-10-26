// Shell adapted from shadcndashboard's FullLayout and vertical Sidebar.
// Pinned upstream revision and MIT notice: ../LICENSES.md.
import { useSyncExternalStore, type CSSProperties } from 'react';
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom';
import { ErrorBoundary } from 'react-error-boundary';
import { Activity, AlertTriangle, ArrowUpRight, Database, ListChecks, LockKeyhole, Radio, X } from 'lucide-react';
import { telemetry } from './telemetry';
import { Badge, Button } from './ui';
import { Separator } from './components/ui/separator';
import { TooltipProvider } from './components/ui/tooltip';
import {
  Sidebar, SidebarContent, SidebarFooter, SidebarGroup, SidebarGroupLabel,
  SidebarHeader, SidebarInset, SidebarMenu, SidebarMenuButton, SidebarMenuItem,
  SidebarProvider, SidebarTrigger, useSidebar,
} from './components/ui/sidebar';

const navigation = [
  {path: '/', label: 'Live overview', icon: Activity},
  {path: '/incidents', label: 'Errors and incidents', icon: AlertTriangle},
  {path: '/sources', label: 'Sources', icon: Radio},
  {path: '/jobs', label: 'Article jobs', icon: ListChecks},
  {path: '/services', label: 'Services and tasks', icon: Database},
];

function MonitoringSidebar() {
  const {pathname} = useLocation();
  const {setOpenMobile} = useSidebar();
  return <Sidebar variant="inset" collapsible="icon" className="monitoring-sidebar **:data-[slot=sidebar-inner]:bg-background **:data-[slot=sidebar-inner]:border **:data-[slot=sidebar-inner]:border-border">
    <SidebarHeader className="flex-row items-center justify-between border-b border-border p-3">
      <Link to="/" className="brand" aria-label="SehaRadar operations overview" onClick={() => setOpenMobile(false)}><img src="/monitoring/logov2-logo-128-128x128.png" width="28" height="28" className="size-7 shrink-0 object-contain" alt="" /><span className="group-data-[collapsible=icon]:hidden">SehaRadar<small>Operations workspace</small></span></Link>
      <Button variant="ghost" size="icon" className="md:hidden" aria-label="Close navigation" onClick={() => setOpenMobile(false)}><X aria-hidden="true" /></Button>
    </SidebarHeader>
    <SidebarContent><SidebarGroup className="px-3 py-4 group-data-[collapsible=icon]:px-2">
      <SidebarGroupLabel>Monitoring</SidebarGroupLabel>
      <nav aria-label="Monitoring screens"><SidebarMenu>{navigation.map(({path, label, icon: Icon}) => <SidebarMenuItem key={path}>
        <SidebarMenuButton isActive={path === '/' ? pathname === '/' : pathname.startsWith(path)} tooltip={label} aria-label={label} render={<NavLink to={path} end={path === '/'} />} onClick={() => setOpenMobile(false)}><Icon aria-hidden="true" /><span>{label}</span></SidebarMenuButton>
      </SidebarMenuItem>)}</SidebarMenu></nav>
    </SidebarGroup></SidebarContent>
    <SidebarFooter className="border-t border-border p-3">
      <div className="sidebar-note group-data-[collapsible=icon]:hidden"><Badge variant="secondary"><LockKeyhole aria-hidden="true" />Read-only</Badge><p>No age-based expiry<br />Size-limited logs and spool<br />External host-loss observer unavailable</p></div>
      <SidebarMenu><SidebarMenuItem><SidebarMenuButton tooltip="Ghost editorial dashboard" aria-label="Ghost editorial dashboard" render={<a href="/ghost/" />}><ArrowUpRight aria-hidden="true" /><span>Ghost editorial dashboard</span></SidebarMenuButton></SidebarMenuItem></SidebarMenu>
    </SidebarFooter>
  </Sidebar>;
}

export function Shell() {
  const reportingFailed = useSyncExternalStore(telemetry.subscribe, telemetry.failed, telemetry.failed);
  const location = useLocation();
  const current = navigation.find(({path}) => path !== '/' && location.pathname.startsWith(path)) ?? navigation[0];
  return <TooltipProvider><a className="skip-link" href="#main">Skip to monitoring evidence</a><SidebarProvider defaultOpen style={{'--sidebar-width-icon': '52px'} as CSSProperties}>
    <MonitoringSidebar />
    <SidebarInset className="monitoring-inset m-2 min-w-0 rounded-none! outline outline-border">
      <header className="app-header"><div className="header-location"><SidebarTrigger aria-label="Toggle monitoring navigation" /><Separator orientation="vertical" className="h-5" /><nav aria-label="Breadcrumb"><span className="breadcrumb-parent">Monitoring <span aria-hidden="true">/</span> </span><span>{current.label}</span></nav></div><Badge variant="outline" className="owner-badge"><LockKeyhole aria-hidden="true" />Owner workspace · read-only</Badge></header>
      <div className="page-content" id="main" tabIndex={-1}>
        {reportingFailed && <p role="alert" className="notice error">Error reporting is unavailable or not durably stored. Reports are bounded in memory; some evidence may be lost.</p>}
        <ErrorBoundary resetKeys={[location.pathname]} onError={() => telemetry.report('render', 'render_failed', location.pathname)} fallbackRender={({resetErrorBoundary}) => <div role="alert" className="notice error"><h1>This view could not render</h1><p>Monitoring evidence is unavailable. Refresh the view or choose another screen.</p><Button onClick={resetErrorBoundary}>Try rendering again</Button></div>}><Outlet /></ErrorBoundary>
        <footer>Private monitoring · source and article text retain their original language · all timestamps include a timezone.</footer>
      </div>
    </SidebarInset>
  </SidebarProvider></TooltipProvider>;
}
