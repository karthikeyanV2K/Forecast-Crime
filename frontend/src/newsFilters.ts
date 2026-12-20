export type Headline = { title: string; url: string; published: string; edition: string; publisher: string; topic: string };
export type Headlines = { fetched_at: string; feeds_ok: number; feeds_total: number; items: Headline[] };

const timestamp = (item: Headline) => Date.parse(item.published);
export function uniqueHeadlines(items: Headline[]): Headline[] {
    const unique = new Map<string, Headline>();
    for (const item of items) {
      if (!/^https:\/\//i.test(item.url)) continue;
      const old = unique.get(item.url);
      if (!old || (timestamp(item) || 0) > (timestamp(old) || 0)) unique.set(item.url, item);
    }
    return [...unique.values()];
}

export function filterHeadlines(all: Headline[], query: string, edition: string, topic: string, sort: string): Headline[] {
    const q = query.trim().toLowerCase();
    return all.filter(i => (!edition || i.edition === edition) && (!topic || i.topic === topic) &&
      (!q || [i.title, i.publisher, i.edition, i.topic].some(v => v?.toLowerCase().includes(q))))
      .sort((a, b) => {
        if (sort === "publisher") return (a.publisher || "").localeCompare(b.publisher || "") || (timestamp(b) || 0) - (timestamp(a) || 0);
        const at = timestamp(a), bt = timestamp(b);
        if (!Number.isFinite(at)) return Number.isFinite(bt) ? 1 : 0;
        if (!Number.isFinite(bt)) return -1;
        return sort === "oldest" ? at - bt : bt - at;
      });
}

