// Intent: review finding on the Now overlay -- the hourly public-repo list
// must not hammer GitHub or stall the agent states when GitHub fails.
import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";
import { publicRepoNames, resetPublicRepoCache } from "./publicRepos.ts";

beforeEach(resetPublicRepoCache);

const reply = (body: unknown, status = 200) =>
	new Response(JSON.stringify(body), { status });

test("private repos are left out and the list is cached for an hour", async () => {
	let calls = 0;
	const fetcher = (async () => {
		calls++;
		return reply([{ name: "obs" }, { name: "client-work", private: true }]);
	}) as typeof fetch;
	assert.deepEqual([...(await publicRepoNames(fetcher, 0))], ["obs"]);
	await publicRepoNames(fetcher, 59 * 60 * 1000);
	assert.equal(calls, 1);
	await publicRepoNames(fetcher, 61 * 60 * 1000);
	assert.equal(calls, 2);
});

test("after a failure GitHub is not asked again for five minutes, and the old list is kept", async () => {
	let calls = 0;
	let fail = false;
	const fetcher = (async () => {
		calls++;
		return fail ? reply({}, 403) : reply([{ name: "obs" }]);
	}) as typeof fetch;
	await publicRepoNames(fetcher, 0);
	fail = true;
	const hour = 60 * 60 * 1000;
	assert.deepEqual([...(await publicRepoNames(fetcher, hour + 1))], ["obs"]);
	assert.equal(calls, 2);
	await publicRepoNames(fetcher, hour + 60_000);
	await publicRepoNames(fetcher, hour + 4 * 60_000);
	assert.equal(calls, 2);
	await publicRepoNames(fetcher, hour + 6 * 60_000);
	assert.equal(calls, 3);
});

test("with no list yet a failure means no name is public", async () => {
	const fetcher = (async () => reply({}, 500)) as typeof fetch;
	assert.equal((await publicRepoNames(fetcher, 0)).size, 0);
});

test("simultaneous calls share one fetch", async () => {
	let calls = 0;
	const fetcher = (async () => {
		calls++;
		await new Promise((r) => setTimeout(r, 10));
		return reply([{ name: "obs" }]);
	}) as typeof fetch;
	await Promise.all([publicRepoNames(fetcher, 0), publicRepoNames(fetcher, 0)]);
	assert.equal(calls, 1);
});
