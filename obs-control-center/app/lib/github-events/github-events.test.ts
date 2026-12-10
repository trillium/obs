// Intent: the task's goal for part github-events - only public repositories
// appear, polling reuses the ETag within the rate limit, toasts show one at a
// time for 6 s, and chat posts only for releases and merged PRs, once a minute.
// The GitHub answers below are shaped like api.github.com's documented
// /users/{user}/events/public and /repos/{owner}/{repo} responses.
import assert from "node:assert/strict";
import { test } from "node:test";
import { createChatPoster } from "./chat.ts";
import { toToast } from "./filter.ts";
import { GithubPoller } from "./poller.ts";
import { ToastQueue } from "./queue.ts";
import type { GithubEvent, Toast } from "./types.ts";

const PUBLIC = { private: false, defaultBranch: "main" };

const push = (ref: string): GithubEvent => ({
	id: "1",
	type: "PushEvent",
	public: true,
	repo: { name: "trillium/obs" },
	payload: { ref, size: 2 },
});
const merged: GithubEvent = {
	id: "2",
	type: "PullRequestEvent",
	public: true,
	repo: { name: "trillium/obs" },
	payload: {
		action: "closed",
		pull_request: {
			merged: true,
			number: 7,
			title: "Add toasts",
			html_url: "https://github.com/trillium/obs/pull/7",
		},
	},
};
const closedUnmerged: GithubEvent = {
	...merged,
	id: "3",
	payload: {
		action: "closed",
		pull_request: { merged: false, number: 8, title: "x" },
	},
};
const release: GithubEvent = {
	id: "4",
	type: "ReleaseEvent",
	public: true,
	repo: { name: "trillium/obs" },
	payload: {
		action: "published",
		release: {
			tag_name: "v1.0.0",
			name: "One",
			html_url: "https://github.com/trillium/obs/releases/v1.0.0",
		},
	},
};
const issue: GithubEvent = {
	id: "5",
	type: "IssuesEvent",
	public: true,
	repo: { name: "trillium/obs" },
	payload: {
		action: "opened",
		issue: {
			number: 3,
			title: "Bug",
			html_url: "https://github.com/trillium/obs/issues/3",
		},
	},
};
const star: GithubEvent = {
	id: "6",
	type: "WatchEvent",
	public: true,
	repo: { name: "a/b" },
	payload: { action: "started" },
};
const fork: GithubEvent = {
	id: "7",
	type: "ForkEvent",
	public: true,
	repo: { name: "a/b" },
	payload: {},
};

test("the six event kinds each become a toast on a public repo", () => {
	const kinds = [
		push("refs/heads/main"),
		merged,
		release,
		issue,
		star,
		fork,
	].map((e) => toToast(e, PUBLIC)?.kind);
	assert.deepEqual(kinds, [
		"push",
		"merge",
		"release",
		"issue",
		"star",
		"fork",
	]);
});

test("a push to a non-default branch and an unmerged close are dropped", () => {
	assert.equal(toToast(push("refs/heads/feature"), PUBLIC), null);
	assert.equal(toToast(closedUnmerged, PUBLIC), null);
	assert.equal(toToast({ ...issue, type: "IssueCommentEvent" }, PUBLIC), null);
});

test("an event naming a private repository, or one that could not be checked, is dropped", () => {
	assert.equal(
		toToast(release, { private: true, defaultBranch: "main" }),
		null,
	);
	assert.equal(toToast(release, null), null);
	assert.equal(toToast({ ...release, public: false }, PUBLIC), null);
});

interface Call {
	url: string;
	ifNoneMatch?: string;
}

/** Stands in for GitHub: honours If-None-Match and serves the repo lookups. */
function fakeGithub(events: GithubEvent[], extra: Record<string, string> = {}) {
	const calls: Call[] = [];
	const f = (async (url: string, init?: RequestInit) => {
		const headers = (init?.headers ?? {}) as Record<string, string>;
		calls.push({ url, ifNoneMatch: headers["if-none-match"] });
		if (url.includes("/events/public")) {
			if (headers["if-none-match"] === '"v1"') {
				return new Response(null, {
					status: 304,
					headers: { "x-poll-interval": "60" },
				});
			}
			return Response.json(events, {
				headers: { etag: '"v1"', "x-poll-interval": "60", ...extra },
			});
		}
		if (url.endsWith("/repos/trillium/secret"))
			return new Response("{}", { status: 404 });
		return Response.json({ private: false, default_branch: "main" });
	}) as unknown as typeof fetch;
	return { f, calls };
}

test("the first poll records history silently, then a 304 reuses the ETag", async () => {
	let now = 1_000_000;
	const gh = fakeGithub([release]);
	const poller = new GithubPoller({
		user: "trillium",
		fetch: gh.f,
		now: () => now,
	});
	assert.deepEqual(await poller.poll(), []);
	assert.equal(gh.calls[0].ifNoneMatch, undefined);
	assert.deepEqual(await poller.poll(), [], "too early: no network call");
	assert.equal(gh.calls.length, 1);
	now += 60_000;
	assert.deepEqual(await poller.poll(), []);
	assert.equal(gh.calls[1].ifNoneMatch, '"v1"');
});

test("new events after the first poll yield toasts, private repos never", async () => {
	let now = 1_000_000;
	let events: GithubEvent[] = [issue];
	const f = (async (url: string) => {
		if (url.includes("/events/public"))
			return Response.json(events, { headers: { "x-poll-interval": "60" } });
		if (url.endsWith("/repos/trillium/secret"))
			return new Response("{}", { status: 404 });
		return Response.json({ private: false, default_branch: "main" });
	}) as unknown as typeof fetch;
	const poller = new GithubPoller({
		user: "trillium",
		fetch: f,
		now: () => now,
	});
	await poller.poll();
	events = [
		{ ...release, repo: { name: "trillium/secret" }, id: "9" },
		release,
		issue,
	];
	now += 60_000;
	const toasts = await poller.poll();
	assert.deepEqual(
		toasts.map((t) => t.id),
		["4"],
	);
});

test("a low rate limit pushes the next poll to the reset time", async () => {
	const now = 1_000_000;
	const reset = Math.floor(now / 1000) + 1800;
	const gh = fakeGithub([], {
		"x-ratelimit-remaining": "2",
		"x-ratelimit-reset": String(reset),
	});
	const poller = new GithubPoller({
		user: "trillium",
		fetch: gh.f,
		now: () => now,
	});
	await poller.poll();
	assert.equal(poller.nextPollAt, reset * 1000);
});

test("a token is sent only when configured", async () => {
	const seen: Array<string | undefined> = [];
	const f = (async (_u: string, init?: RequestInit) => {
		seen.push((init?.headers as Record<string, string>).authorization);
		return Response.json([]);
	}) as unknown as typeof fetch;
	await new GithubPoller({ user: "t", token: "tok", fetch: f }).poll();
	await new GithubPoller({ user: "t", fetch: f }).poll();
	assert.deepEqual(seen, ["Bearer tok", undefined]);
});

test("the toast queue shows one toast at a time for 6000 ms each", () => {
	const timers: Array<{ fn: () => void; ms: number }> = [];
	const shown: Array<string | null> = [];
	const q = new ToastQueue((t) => shown.push(t?.id ?? null), {
		setTimeout: (fn, ms) => timers.push({ fn, ms }),
		clearTimeout: () => {},
	});
	const t = (id: string): Toast => ({
		id,
		kind: "star",
		repo: "a/b",
		title: "",
		url: "",
	});
	q.push(t("a"));
	q.push(t("b"));
	q.push(t("a"));
	assert.deepEqual(shown, ["a"]);
	assert.equal(timers[0].ms, 6000);
	timers[0].fn();
	assert.deepEqual(shown, ["a", "b"]);
	timers[1].fn();
	assert.deepEqual(shown, ["a", "b", null]);
});

test("chat posts only releases and merged PRs, once a minute, and only when enabled", async () => {
	let now = 0;
	const bodies: string[] = [];
	const f = (async (_u: string, init?: RequestInit) => {
		bodies.push(String(init?.body));
		return new Response("{}", { status: 200 });
	}) as unknown as typeof fetch;
	const mk = (enabled: boolean) =>
		createChatPoster({
			enabled,
			firebotUrl: "http://127.0.0.1:7472",
			fetch: f,
			now: () => now,
		});
	const tt = (e: GithubEvent) => toToast(e, PUBLIC) as Toast;

	assert.equal(await mk(false)(tt(release)), false);
	const post = mk(true);
	assert.equal(await post(tt(push("refs/heads/main"))), false);
	assert.equal(await post(tt(release)), true);
	now = 59_000;
	assert.equal(await post(tt(merged)), false);
	now = 60_000;
	assert.equal(await post(tt(merged)), true);
	assert.equal(bodies.length, 2);
	assert.match(bodies[0], /Released One/);
});

test("an unreachable Firebot does not throw", async () => {
	const f = (async () => {
		throw new Error("ECONNREFUSED");
	}) as unknown as typeof fetch;
	const post = createChatPoster({ enabled: true, firebotUrl: "x", fetch: f });
	assert.equal(await post(toToast(release, PUBLIC) as Toast), false);
});
