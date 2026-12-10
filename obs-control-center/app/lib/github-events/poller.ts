import { toToast } from "./filter.ts";
import type { GithubEvent, RepoInfo, Toast } from "./types.ts";

const API = "https://api.github.com";
const DEFAULT_INTERVAL_MS = 60_000;
/** Stop spending the hourly allowance when this few calls remain. */
const RATE_FLOOR = 5;

export interface PollerOptions {
	user: string;
	/** Optional read-only token; raises the limit from 60 to 5000 an hour. */
	token?: string;
	fetch?: typeof fetch;
	now?: () => number;
}

/**
 * Polls /users/{user}/events/public with If-None-Match. A 304 does not count
 * against the rate limit. X-Poll-Interval and the rate-limit headers set when
 * the next poll may happen. The first successful poll only records what is
 * already there, so starting the service does not replay old activity.
 */
export class GithubPoller {
	private etag: string | null = null;
	private seen = new Set<string>();
	private primed = false;
	private repos = new Map<string, RepoInfo | null>();
	private nextAt = 0;
	private doFetch: typeof fetch;
	private now: () => number;

	private options: PollerOptions;

	constructor(options: PollerOptions) {
		this.options = options;
		this.doFetch = options.fetch ?? fetch;
		this.now = options.now ?? Date.now;
	}

	/** Earliest time poll() will hit the network again. */
	get nextPollAt(): number {
		return this.nextAt;
	}

	/** Returns new toasts, oldest first. Returns [] when it is too early or nothing changed. */
	async poll(): Promise<Toast[]> {
		if (this.now() < this.nextAt) return [];
		const headers: Record<string, string> = {
			accept: "application/vnd.github+json",
			"user-agent": "obs-control-center",
		};
		if (this.etag) headers["if-none-match"] = this.etag;
		if (this.options.token)
			headers.authorization = `Bearer ${this.options.token}`;

		let res: Response;
		try {
			res = await this.doFetch(
				`${API}/users/${encodeURIComponent(this.options.user)}/events/public?per_page=30`,
				{ headers },
			);
		} catch {
			this.nextAt = this.now() + DEFAULT_INTERVAL_MS;
			return [];
		}
		this.schedule(res);
		if (res.status === 304 || !res.ok) return [];

		this.etag = res.headers.get("etag") ?? this.etag;
		const events = (await res.json()) as GithubEvent[];
		const fresh = events.filter((e) => !this.seen.has(e.id)).reverse();
		for (const e of fresh) this.seen.add(e.id);
		if (!this.primed) {
			this.primed = true;
			return [];
		}

		const toasts: Toast[] = [];
		for (const event of fresh) {
			if (event.public === false) continue;
			const repo = await this.repoInfo(event.repo.name);
			const toast = toToast(event, repo);
			if (toast) toasts.push(toast);
		}
		return toasts;
	}

	private schedule(res: Response): void {
		const interval =
			Number(res.headers.get("x-poll-interval")) * 1000 || DEFAULT_INTERVAL_MS;
		this.nextAt = this.now() + interval;
		const remaining = res.headers.get("x-ratelimit-remaining");
		const reset = Number(res.headers.get("x-ratelimit-reset"));
		if (remaining !== null && Number(remaining) < RATE_FLOOR && reset) {
			this.nextAt = Math.max(this.nextAt, reset * 1000);
		}
		if (res.status === 403 || res.status === 429) {
			const retry = Number(res.headers.get("retry-after")) * 1000;
			this.nextAt = Math.max(
				this.nextAt,
				reset ? reset * 1000 : this.now() + (retry || 15 * 60_000),
			);
		}
	}

	/** Cached per repository; null means unknown or unreachable, which the filter treats as private. */
	private async repoInfo(name: string): Promise<RepoInfo | null> {
		if (this.repos.has(name)) return this.repos.get(name) ?? null;
		const headers: Record<string, string> = {
			accept: "application/vnd.github+json",
			"user-agent": "obs-control-center",
		};
		if (this.options.token)
			headers.authorization = `Bearer ${this.options.token}`;
		try {
			const res = await this.doFetch(`${API}/repos/${name}`, { headers });
			if (!res.ok) {
				// A 404 is how GitHub answers for a repo that is private or gone; remember it.
				if (res.status === 404) this.repos.set(name, null);
				return null;
			}
			const body = (await res.json()) as {
				private: boolean;
				default_branch: string;
			};
			const info = {
				private: body.private,
				defaultBranch: body.default_branch,
			};
			this.repos.set(name, info);
			return info;
		} catch {
			return null;
		}
	}
}
