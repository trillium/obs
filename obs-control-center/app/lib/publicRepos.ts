const HOUR_MS = 60 * 60 * 1000;

export const GITHUB_OWNER = process.env.OCC_GITHUB_OWNER ?? "trillium";

let cache: { at: number; names: Set<string> } | null = null;

/** Names of the owner's public repositories; refreshed hourly, and the last good list is kept when GitHub fails. */
export async function publicRepoNames(
	fetcher: typeof fetch = fetch,
	now = Date.now(),
): Promise<Set<string>> {
	if (cache && now - cache.at < HOUR_MS) return cache.names;
	try {
		const names = new Set<string>();
		for (let page = 1; page <= 10; page++) {
			const response = await fetcher(
				`https://api.github.com/users/${GITHUB_OWNER}/repos?type=owner&per_page=100&page=${page}`,
				{ headers: { accept: "application/vnd.github+json" } },
			);
			if (!response.ok) throw new Error(`GitHub answered ${response.status}`);
			const repos = (await response.json()) as {
				name: string;
				private?: boolean;
			}[];
			for (const repo of repos) if (!repo.private) names.add(repo.name);
			if (repos.length < 100) break;
		}
		cache = { at: now, names };
	} catch {
		// Retry on the next request, but keep any earlier list; with none, no name is public.
		return cache?.names ?? new Set();
	}
	return cache.names;
}

export function resetPublicRepoCache() {
	cache = null;
}
