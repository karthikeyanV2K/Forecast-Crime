import { useMemo, useState } from "react";

import { uniqueHeadlines, filterHeadlines, type Headlines } from "./newsFilters";
export type { Headlines } from "./newsFilters";

function dateLabel(value: string) {
  const date = new Date(value);
  return Number.isFinite(date.getTime()) ? date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "Publication time unknown";
}

export default function NewsFeed({ feed, status }: { feed?: Headlines; status: string }) {
  const [query, setQuery] = useState("");
  const [edition, setEdition] = useState("");
  const [topic, setTopic] = useState("");
  const [sort, setSort] = useState("newest");
  const [limit, setLimit] = useState(8);
  const all = useMemo(() => uniqueHeadlines(feed?.items || []), [feed]);
  const editions = useMemo(() => [...new Set(all.map(i => i.edition).filter(Boolean))].sort(), [all]);
  const topics = useMemo(() => [...new Set(all.map(i => i.topic).filter(Boolean))].sort(), [all]);
  const filtered = useMemo(() => filterHeadlines(all, query, edition, topic, sort), [all, edition, topic, sort, query]);
  const change = (setter: (v: string) => void, v: string) => { setter(v); setLimit(8); };
  const stale = feed && Date.now() - Date.parse(feed.fetched_at) > 24 * 3600_000;

  return <section id="news-feed" className="monitor-card news-panel">
    <div className="monitor-heading"><div><h2>Crime headlines</h2><p>Reporting from news publishers, not official incident evidence.</p></div><span className="monitor-tag">{feed ? `${feed.feeds_ok}/${feed.feeds_total} feeds` : "Unavailable"}</span></div>
    <p className={stale || !feed ? "monitor-warning" : "monitor-meta"}>{status}{feed ? ` · ${stale ? "Last saved (stale)" : "Collected"} ${dateLabel(feed.fetched_at)}` : ""}</p>
    <div className="news-filters">
      <label className="news-search">Search headlines<input type="search" placeholder="Search title or publisher" value={query} onChange={e => change(setQuery, e.target.value)} /></label>
      <label>Region<select value={edition} onChange={e => change(setEdition, e.target.value)}><option value="">All regions</option>{editions.map(v => <option key={v}>{v}</option>)}</select></label>
      <label>Topic<select value={topic} onChange={e => change(setTopic, e.target.value)}><option value="">All topics</option>{topics.map(v => <option key={v}>{v}</option>)}</select></label>
      <label>Sort<select value={sort} onChange={e => change(setSort, e.target.value)}><option value="newest">Newest first</option><option value="oldest">Oldest first</option><option value="publisher">Publisher A–Z</option></select></label>
    </div>
    <p className="monitor-meta" aria-live="polite">{filtered.length} of {all.length} saved headlines</p>
    <ul className="news-list">
      {filtered.slice(0, limit).map(item => <li key={item.url}><article>
        <div className="news-labels"><span>{item.edition}</span><span>{item.topic}</span></div>
        <a href={item.url} target="_blank" rel="noopener noreferrer">{item.title}<span aria-hidden="true"> ↗</span></a>
        <p>{item.publisher} · <time dateTime={item.published}>{dateLabel(item.published)}</time></p>
      </article></li>)}
    </ul>
    {feed && !filtered.length && <p className="monitor-meta">No matching headlines. Try another filter.</p>}
    {filtered.length > limit && <button className="monitor-button news-more" onClick={() => setLimit(n => n + 8)}>Show more ({filtered.length - limit} remaining)</button>}
  </section>;
}
