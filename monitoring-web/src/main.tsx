import { createRoot } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createBrowserRouter, RouterProvider } from 'react-router-dom';
import { telemetry } from './telemetry';
import { Shell } from './layout';
import { IncidentsScreen, IncidentScreen, JobsScreen, JobScreen, OverviewScreen, ServicesScreen, SourcesScreen, SourceScreen } from './screens';
import './style.css';

window.addEventListener('error', () => telemetry.report('unhandled', 'unhandled_error', location.pathname));
window.addEventListener('unhandledrejection', () => telemetry.report('unhandled', 'unhandled_rejection', location.pathname));
setInterval(() => { void telemetry.flush(); }, 1000);

// Preserve the monitoring mount and all existing evidence routes.
const router = createBrowserRouter([{Component: Shell, children: [
  {index: true, Component: OverviewScreen}, {path: 'incidents', Component: IncidentsScreen},
  {path: 'incidents/:id', Component: IncidentScreen}, {path: 'sources', Component: SourcesScreen},
  {path: 'sources/:id', Component: SourceScreen}, {path: 'jobs', Component: JobsScreen},
  {path: 'jobs/:id', Component: JobScreen}, {path: 'services', Component: ServicesScreen},
  {path: '*', element: <><h1>Monitoring view not found</h1><a href="/monitoring/">Return to live overview</a></>},
]}], {basename: '/monitoring'});
createRoot(document.getElementById('root')!).render(<QueryClientProvider client={new QueryClient()}><RouterProvider router={router} /></QueryClientProvider>);
