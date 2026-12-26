import evidence from "../../data/history-validation.json";

const names: Record<string, string> = {
  "baseline_180d": "180 days (baseline)", "1y": "1 year", "3y": "3 years",
  "5y": "5 years", "10y": "10 years", "20y": "20 years",
};
const labels: Record<string, string> = {
  "econ-corruption": "Corruption", "econ-environ": "Environmental offences",
  "hom-victim": "Homicide victims", "other-crime": "Other offences",
  "tip-offences": "Trafficking offences", "violent-offences": "Violent offences",
  "world-bank-rate": "Homicide rate",
};
export default function HistoryValidation() {
  // The checked-in evidence is bundled so this historical panel remains
  // readable during Render cold starts; it is not a live forecast.
  const c = evidence.chicago;
  const baseline = c.mae.holdout[c.baseline as keyof typeof c.mae.holdout];
  const selected = c.mae.holdout[c.selected as keyof typeof c.mae.holdout];
  const improvement = (baseline - selected) / baseline * 100;
  const annual = Object.entries(evidence.annual);
  const eligible = annual.reduce((n, [, a]) => n + a.eligible_series, 0);
  const total = annual.reduce((n, [, a]) => n + a.series, 0);
  return <section id="history-validation" className="monitor-card" aria-labelledby="history-validation-title">
    <div className="monitor-heading">
      <div><h2 id="history-validation-title">Historical model validation</h2>
        <p>Archive-based research, not a live incident prediction.</p></div>
      <span className="monitor-tag">Retrospective · not promoted</span>
    </div>
    <h3>Chicago · citywide hourly reported counts</h3>
    <p>Selected using {c.selection_period}; evaluated separately in {c.holdout_period}. The selected {names[c.selected]} window had {selected.toFixed(2)} reports of mean absolute error per hour, compared with {baseline.toFixed(2)} for the baseline ({Math.abs(improvement).toFixed(1)}% {improvement >= 0 ? "lower" : "higher"} error).</p>
    <p className="monitor-meta">{c.scored_hours.holdout.toLocaleString()} observed holdout hours · {c.origins.holdout} weekly forecast origins · {c.reporting_embargo_days}-day training embargo. Lower error is better.</p>
    <div style={{overflowX:"auto"}} tabIndex={0} aria-label="Hourly model comparison">
      <table style={{width:"100%",textAlign:"left",borderCollapse:"collapse",fontSize:13}}>
        <thead><tr><th scope="col">History window</th><th scope="col">Development MAE</th><th scope="col">Holdout MAE</th></tr></thead>
        <tbody>{Object.entries(names).map(([key, name]) => <tr key={key}>
          <th scope="row" style={{padding:"8px 4px"}}>{name}{c.selected === key ? " · selected" : ""}</th>
          <td>{c.mae.selection[key as keyof typeof c.mae.selection].toFixed(2)}</td>
          <td>{c.mae.holdout[key as keyof typeof c.mae.holdout].toFixed(2)}</td>
        </tr>)}</tbody>
      </table>
    </div>
    <h3>Worldwide · annual historical series</h3>
    <p>{eligible.toLocaleString()} of {total.toLocaleString()} source-specific series had enough continuous observations for this three-year-horizon test. Series are not unique countries.</p>
    <div style={{overflowX:"auto"}} tabIndex={0} aria-label="Annual archive comparison">
      <table style={{width:"100%",textAlign:"left",borderCollapse:"collapse",fontSize:13}}>
        <thead><tr><th scope="col">Dataset</th><th scope="col">Eligible / total</th><th scope="col">Holdout wins</th><th scope="col">Median error ratio</th></tr></thead>
        <tbody>{annual.map(([key, a]) => <tr key={key}>
          <th scope="row" style={{padding:"8px 4px"}}>{labels[key] ?? key}</th>
          <td>{a.eligible_series} / {a.series}</td>
          <td>{a.eligible_series ? a.holdout_wins : "—"}</td>
          <td>{a.median_relative_mae === null ? "—" : a.median_relative_mae.toFixed(2)}</td>
        </tr>)}</tbody>
      </table>
    </div>
    <p className="monitor-meta">Ratio 1.00 means equal to persistence; below 1 is better. Zero-baseline series are excluded from the ratio, not from eligibility.</p>
    <h3>India · annual archive</h3>
    <p>{evidence.india.observations.toLocaleString()} aggregate observations for {evidence.india.years.join(", ")}. Insufficient continuous history for time-series validation.</p>
    <p className="monitor-warning">Historical publication versions are unavailable. This research cannot establish prospective accuracy, street-level safety, or the date and time of a particular incident. Live forecasts are unchanged.</p>
  </section>;
}
