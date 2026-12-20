import { Icon } from "./AppParts";
import ForecastMonitor from "./ForecastMonitor";

export default function App() {
  return <div className="app-bg min-h-screen">
    <header className="dashboard-header">
      <div className="dashboard-shell dashboard-header-inner">
        <a className="dashboard-brand" href="/" aria-label="Forecast-Crime home"><span className="dashboard-brand-mark" aria-hidden="true"><img src="/favicon.svg" alt="" width="30" height="30" /></span><span><strong>Forecast-Crime</strong><small>Global incident intelligence</small></span></a>
        <span className="monitor-tag">Read-only · official sources</span>
      </div>
    </header>
    <main className="dashboard-shell dashboard-main">
      <nav aria-label="Public dashboard sections" className="public-nav">
        <a href="#city-forecasts"><Icon name="forecast" />Forecasts</a>
        <a href="#live-map"><Icon name="map" />Street map</a>
        <a href="#news-feed"><Icon name="news" />News</a>
        <a href="#verification"><Icon name="engine" />Comparison</a>
        <a href="#retraining"><Icon name="forecast" />Retraining</a>
      </nav>
      <ForecastMonitor />
    </main>
  </div>;
}
