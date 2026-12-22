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
	log?: (message: string) => void;
}

/**
 * Polls /users/{user}/events/public with If-None-Match. X-Poll-Interval and
 * the rate-limit headers set when the next poll may happen. A 304 is free
 * against the rate limit only when the request carries a token; without one
 * every call, 304 included, spends one of the 60 an hour. The first
 * successful poll only records what is already there, so starting the
 * service does not replay old activity.
 */
export class GithubPoller {
	private etag: string | null = null;
	private seen = new Set<string>();
	private primed = false;
	private repos = new Map<string, RepoInfo | null>();
	private nextAt = 0;
	private lastStatus = -1;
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

	/** Returns new toasts, oldest first. Returns [] when it is too early, nothing changed or GitHub failed; never throws. */
	async poll(): Promise<Toast[]> {
		if (this.now() < this.nextAt) return [];
		try {
			return await this.fetchToasts();
		} catch (error) {
			this.nextAt = this.now() + DEFAULT_INTERVAL_MS;
			this.report(0, `poll failed: ${String(error)}`);
			return [];
		}
	}

	private headers(): Record<string, string> {
		const headers: Record<string, string> = {
			accept: "application/vnd.github+json",
			"user-agent": "obs-control-center",
		};
		if (this.options.token)
			headers.authorization = `Bearer ${this.options.token}`;
		return headers;
	}

	private async fetchToasts(): Promise<Toast[]> {
		const headers = this.headers();
		if (this.etag) headers["if-none-match"] = this.etag;
		const res = await this.doFetch(
			`${API}/users/${encodeURIComponent(this.options.user)}/events/public?per_page=30`,
			{ headers, signal: AbortSignal.timeout(15_000) },
		);
		this.schedule(res);
		if (res.status === 304) {
			this.lastStatus = 304;
			return [];
		}
		if (!res.ok) {
			this.report(res.status, `GitHub answered ${res.status}`);
			return [];
		}
		this.lastStatus = res.status;

		// The ETag is kept only once the body parsed, so a cut-off answer is
		// fetched again instead of being skipped by the next 304.
		const events = (await res.json()) as GithubEvent[];
		this.etag = res.headers.get("etag") ?? this.etag;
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
			const prTitle =
				repo &&
				!repo.private &&
				event.type === "PullRequestEvent" &&
				event.payload.action === "merged"
					? await this.pullTitle(event)
					: undefined;
			const toast = toToast(event, repo, prTitle);
			if (toast) toasts.push(toast);
		}
		return toasts;
	}

	/** Logs a failing status once until the status changes. */
	private report(status: number, message: string): void {
		if (status === this.lastStatus && status !== 0) return;
		this.lastStatus = status;
		(this.options.log ?? console.error)(`[github-events] ${message}`);
	}

	/** GitHub's documented order: retry-after, then the reset time once remaining is 0, else the poll interval. */
	private schedule(res: Response): void {
		const interval =
			Number(res.headers.get("x-poll-interval")) * 1000 || DEFAULT_INTERVAL_MS;
		const remaining = res.headers.get("x-ratelimit-remaining");
		const reset = Number(res.headers.get("x-ratelimit-reset")) * 1000;
		let wait = this.now() + interval;
		if (remaining !== null && Number(remaining) < RATE_FLOOR && reset) {
			wait = Math.max(wait, reset);
		}
		if (res.status === 403 || res.status === 429) {
			const retry = Number(res.headers.get("retry-after")) * 1000;
			if (retry) wait = Math.max(wait, this.now() + retry);
			else if (remaining === "0" && reset) wait = Math.max(wait, reset);
		}
		this.nextAt = wait;
	}

	/** The title of a merged pull request, which the event no longer carries; undefined when the lookup fails. */
	private async pullTitle(event: GithubEvent): Promise<string | undefined> {
		const number = event.payload.pull_request?.number;
		if (number === undefined) return undefined;
		try {
			const res = await this.doFetch(
				`${API}/repos/${event.repo.name}/pulls/${number}`,
				{ headers: this.headers(), signal: AbortSignal.timeout(15_000) },
			);
			if (!res.ok) return undefined;
			return ((await res.json()) as { title?: string }).title;
		} catch {
			return undefined;
		}
	}

	/** Cached per repository; null means unknown or unreachable, which the filter treats as private. */
	private async repoInfo(name: string): Promise<RepoInfo | null> {
		if (this.repos.has(name)) return this.repos.get(name) ?? null;
		try {
			const res = await this.doFetch(`${API}/repos/${name}`, {
				headers: this.headers(),
				signal: AbortSignal.timeout(15_000),
			});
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
