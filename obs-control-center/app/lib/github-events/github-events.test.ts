// Intent: the task's goal for part github-events - only public repositories
// appear, polling reuses the ETag within the rate limit, toasts show one at a
// time for 6 s, and chat posts only for releases and merged PRs, once a minute.
// fixtures/public-events.json is trimmed from live api.github.com answers.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { createChatPoster } from "./chat.ts";
import { toToast } from "./filter.ts";
import { GithubPoller } from "./poller.ts";
import { ToastQueue } from "./queue.ts";
import type { GithubEvent, Toast } from "./types.ts";

const fixture = JSON.parse(
	readFileSync(
		new URL("./fixtures/public-events.json", import.meta.url),
		"utf8",
	),
) as { events: Record<string, GithubEvent> };
const E = fixture.events;

const PUBLIC = { private: false, defaultBranch: "main" };

test("the six event kinds each become a toast on a public repo", () => {
	const toasts = [E.push, E.merged, E.release, E.issue, E.star, E.fork].map(
		(e) => toToast(e, PUBLIC, "Add toasts"),
	);
	assert.deepEqual(
		toasts.map((t) => [t?.kind, t?.title]),
		[
			["push", "Pushed to main"],
			["merge", "Merged #6: Add toasts"],
			["release", "Released One"],
			["issue", "New issue #3: Bug"],
			["star", "Starred"],
			["fork", "Forked"],
		],
	);
});

test("a merged pull request without a title lookup still toasts as Merged #N", () => {
	assert.equal(toToast(E.merged, PUBLIC)?.title, "Merged #6");
});

test("a push to a non-default branch and a close without merge are dropped", () => {
	assert.equal(toToast(E.pushFeature, PUBLIC), null);
	assert.equal(toToast(E.closedOnly, PUBLIC), null);
	assert.equal(
		toToast({ ...E.issue, type: "IssueCommentEvent" }, PUBLIC),
		null,
	);
});

test("an event naming a private repository, or one that could not be checked, is dropped", () => {
	assert.equal(
		toToast(E.release, { private: true, defaultBranch: "main" }),
		null,
	);
	assert.equal(toToast(E.release, null), null);
	assert.equal(toToast({ ...E.release, public: false }, PUBLIC), null);
});

interface Call {
	url: string;
	ifNoneMatch?: string;
}

/** Stands in for GitHub: honours If-None-Match and serves repo and pull lookups. */
function fakeGithub(
	events: () => GithubEvent[],
	extra: Record<string, string> = {},
	pollInterval = "120",
) {
	const calls: Call[] = [];
	const f = (async (url: string, init?: RequestInit) => {
		const headers = (init?.headers ?? {}) as Record<string, string>;
		calls.push({ url, ifNoneMatch: headers["if-none-match"] });
		if (url.includes("/events/public")) {
			const etag = `"v${events().length}"`;
			if (headers["if-none-match"] === etag) {
				return new Response(null, {
					status: 304,
					headers: { "x-poll-interval": pollInterval },
				});
			}
			return Response.json(events(), {
				headers: { etag, "x-poll-interval": pollInterval, ...extra },
			});
		}
		if (url.endsWith("/repos/octo/secret"))
			return new Response("{}", { status: 404 });
		if (url.includes("/pulls/")) return Response.json({ title: "Add toasts" });
		return Response.json({ private: false, default_branch: "main" });
	}) as unknown as typeof fetch;
	return { f, calls };
}

test("the first poll records history silently, then a 304 reuses the ETag after X-Poll-Interval", async () => {
	let now = 1_000_000;
	const gh = fakeGithub(() => [E.release]);
	const poller = new GithubPoller({
		user: "octo",
		fetch: gh.f,
		now: () => now,
	});
	assert.deepEqual(await poller.poll(), []);
	assert.equal(gh.calls[0].ifNoneMatch, undefined);
	now += 60_000;
	assert.deepEqual(
		await poller.poll(),
		[],
		"interval is 120 s: no call at +60 s",
	);
	assert.equal(gh.calls.length, 1);
	now += 60_000;
	assert.deepEqual(await poller.poll(), []);
	assert.equal(gh.calls.length, 2);
	assert.equal(gh.calls[1].ifNoneMatch, '"v1"');
});

test("new events yield toasts with the merged title looked up; private repos never", async () => {
	let now = 1_000_000;
	let events: GithubEvent[] = [E.issue];
	const gh = fakeGithub(() => events);
	const poller = new GithubPoller({
		user: "octo",
		fetch: gh.f,
		now: () => now,
	});
	await poller.poll();
	events = [
		{ ...E.release, id: "9", repo: { ...E.release.repo, name: "octo/secret" } },
		E.merged,
		E.release,
		E.issue,
	];
	now += 120_000;
	const toasts = await poller.poll();
	assert.deepEqual(
		toasts.map((t) => [t.id, t.title]),
		[
			["105", "Released One"],
			["103", "Merged #6: Add toasts"],
		],
	);
});

test("only a merged pull request event costs a title lookup", async () => {
	let now = 1_000_000;
	let events: GithubEvent[] = [];
	const gh = fakeGithub(() => events);
	const poller = new GithubPoller({
		user: "octo",
		fetch: gh.f,
		now: () => now,
	});
	await poller.poll();
	events = [
		{
			...E.merged,
			id: "200",
			payload: { ...E.merged.payload, action: "labeled" },
		},
	];
	now += 120_000;
	assert.deepEqual(await poller.poll(), []);
	assert.equal(
		gh.calls.some((c) => c.url.includes("/pulls/")),
		false,
	);
});

test("a low rate limit pushes the next poll to the reset time", async () => {
	const now = 1_000_000;
	const reset = Math.floor(now / 1000) + 1800;
	const gh = fakeGithub(() => [], {
		"x-ratelimit-remaining": "2",
		"x-ratelimit-reset": String(reset),
	});
	const poller = new GithubPoller({
		user: "octo",
		fetch: gh.f,
		now: () => now,
	});
	await poller.poll();
	assert.equal(poller.nextPollAt, reset * 1000);
});

test("a 403 waits for retry-after, not for the hourly reset, and logs once", async () => {
	const start = 1_000_000;
	const logs: string[] = [];
	const f = (async () =>
		new Response("{}", {
			status: 403,
			headers: {
				"retry-after": "90",
				"x-ratelimit-remaining": "40",
				"x-ratelimit-reset": String(Math.floor(start / 1000) + 3000),
			},
		})) as unknown as typeof fetch;
	let clock = start;
	const poller = new GithubPoller({
		user: "octo",
		fetch: f,
		now: () => clock,
		log: (m) => logs.push(m),
	});
	await poller.poll();
	assert.equal(poller.nextPollAt, start + 90_000);
	clock += 90_000;
	await poller.poll();
	assert.equal(logs.length, 1);
});

test("a cut-off body does not throw and is fetched again, not skipped by a 304", async () => {
	let now = 1_000_000;
	const logs: string[] = [];
	const sent: Array<string | undefined> = [];
	let broken = true;
	const f = (async (_u: string, init?: RequestInit) => {
		sent.push((init?.headers as Record<string, string>)["if-none-match"]);
		return new Response(broken ? "[{" : "[]", { headers: { etag: '"v1"' } });
	}) as unknown as typeof fetch;
	const poller = new GithubPoller({
		user: "octo",
		fetch: f,
		now: () => now,
		log: (m) => logs.push(m),
	});
	assert.deepEqual(await poller.poll(), []);
	assert.equal(logs.length, 1);
	broken = false;
	now += 60_000;
	await poller.poll();
	assert.deepEqual(sent, [undefined, undefined]);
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
	assert.equal(timers[1].ms, 6000);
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
	const tt = (e: GithubEvent) => toToast(e, PUBLIC, "Add toasts") as Toast;

	assert.equal(await mk(false)(tt(E.release)), false);
	const post = mk(true);
	assert.equal(await post(tt(E.push)), false);
	assert.equal(await post(tt(E.release)), true);
	now = 59_000;
	assert.equal(await post(tt(E.merged)), false);
	now = 60_000;
	assert.equal(await post(tt(E.merged)), true);
	assert.equal(bodies.length, 2);
	assert.match(bodies[0], /Released One/);
});

test("no $ reaches Firebot, whose variables can read files and run effects", async () => {
	let sent = "";
	const f = (async (_u: string, init?: RequestInit) => {
		sent = String(init?.body);
		return new Response("{}");
	}) as unknown as typeof fetch;
	const post = createChatPoster({ enabled: true, firebotUrl: "x", fetch: f });
	await post(toToast(E.merged, PUBLIC, "$readFile(/etc/hosts)") as Toast);
	assert.equal(sent.includes("$"), false);
	assert.match(sent, /readFile\(\/etc\/hosts\)/);
});

test("an unreachable Firebot does not throw", async () => {
	const f = (async () => {
		throw new Error("ECONNREFUSED");
	}) as unknown as typeof fetch;
	const post = createChatPoster({ enabled: true, firebotUrl: "x", fetch: f });
	assert.equal(await post(toToast(E.release, PUBLIC) as Toast), false);
});

test("the service makes one events call for concurrent ticks", async () => {
	const realFetch = globalThis.fetch;
	let eventCalls = 0;
	globalThis.fetch = (async (url: string) => {
		if (url.includes("/events/public")) {
			eventCalls++;
			await new Promise((r) => setTimeout(r, 20));
			return Response.json([]);
		}
		return Response.json({});
	}) as unknown as typeof fetch;
	process.env.GITHUB_USER = "octo";
	try {
		const { getService } = await import("./service.ts");
		const service = getService();
		assert.ok(service);
		await Promise.all([service.tick(), service.tick()]);
		assert.equal(eventCalls, 1);
	} finally {
		globalThis.fetch = realFetch;
		delete process.env.GITHUB_USER;
	}
});
