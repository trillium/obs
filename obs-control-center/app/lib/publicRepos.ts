const HOUR_MS = 60 * 60 * 1000;
const RETRY_MS = 5 * 60 * 1000;
const FETCH_TIMEOUT_MS = 4000;

export const GITHUB_OWNER = process.env.OCC_GITHUB_OWNER ?? "trillium";

let cache: { at: number; names: Set<string> } | null = null;
let failedAt: number | null = null;
let inFlight: Promise<Set<string>> | null = null;

async function fetchNames(fetcher: typeof fetch): Promise<Set<string>> {
	const names = new Set<string>();
	for (let page = 1; page <= 10; page++) {
		const response = await fetcher(
			`https://api.github.com/users/${GITHUB_OWNER}/repos?type=owner&per_page=100&page=${page}`,
			{
				headers: { accept: "application/vnd.github+json" },
				signal: AbortSignal.timeout(FETCH_TIMEOUT_MS),
			},
		);
		if (!response.ok) throw new Error(`GitHub answered ${response.status}`);
		const repos = (await response.json()) as {
			name: string;
			private?: boolean;
		}[];
		for (const repo of repos) if (!repo.private) names.add(repo.name);
		if (repos.length < 100) break;
	}
	return names;
}

/**
 * Names of the owner's public repositories, refreshed hourly. Every overlay
 * polls every few seconds, so concurrent calls share one fetch, and after a
 * failure GitHub is left alone for five minutes (a rate limit would otherwise
 * be hit on every poll). The last good list is kept; with none, no name is public.
 */
export async function publicRepoNames(
	fetcher: typeof fetch = fetch,
	now = Date.now(),
): Promise<Set<string>> {
	if (cache && now - cache.at < HOUR_MS) return cache.names;
	if (failedAt !== null && now - failedAt < RETRY_MS) {
		return cache?.names ?? new Set();
	}
	inFlight ??= fetchNames(fetcher)
		.then((names) => {
			cache = { at: now, names };
			failedAt = null;
			return names;
		})
		.catch(() => {
			failedAt = now;
			return cache?.names ?? new Set<string>();
		})
		.finally(() => {
			inFlight = null;
		});
	return inFlight;
}

export function resetPublicRepoCache() {
	cache = null;
	failedAt = null;
	inFlight = null;
}
