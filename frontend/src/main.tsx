import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'

// Translate saved links from the retired standalone dashboard.
if (/^\/hourly\/?$/.test(window.location.pathname)) {
  const aliases: Record<string,string> = { world: "news-feed", areas: "city-forecasts", audit: "verification" };
  const old = window.location.hash.slice(1);
  const hash = aliases[old] || old || "live-map";
  window.history.replaceState(null, "", "/" + window.location.search + "#" + hash);
  // React mounts the target asynchronously.
  window.requestAnimationFrame(() => window.requestAnimationFrame(() =>
    document.getElementById(hash)?.scrollIntoView()));
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
