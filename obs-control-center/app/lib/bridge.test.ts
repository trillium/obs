// Intent: the OBS-22 agent-overlay plan, part 7 -- the overlay shows agents
// offline when the herdr bridge is down, and online readings come from the
// bridge's /api/snapshot and /api/agent-activity.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { readAgents } from "./bridge.ts";

const fixture = (name: string) =>
	readFileSync(new URL(name, import.meta.url), "utf8");
const publicRepos = async () => new Set(["obs"]);

test("a bridge nobody listens on reads as offline, every agent idle with no name", async () => {
	const probe = createServer().listen(0, "127.0.0.1");
	await new Promise((r) => probe.once("listening", r));
	const { port } = probe.address() as AddressInfo;
	await new Promise((r) => probe.close(r));

	const reading = await readAgents(publicRepos, `http://127.0.0.1:${port}`);
	assert.equal(reading.bridge, "offline");
	assert.deepEqual(
		reading.agents.map((a) => [a.agent, a.state, a.project]),
		[
			["claude", "idle", null],
			["pi", "idle", null],
			["agy", "idle", null],
		],
	);
});

test("a bridge answering with an error reads as offline", async () => {
	const server = createServer((_, res) => res.writeHead(503).end()).listen(
		0,
		"127.0.0.1",
	);
	await new Promise((r) => server.once("listening", r));
	try {
		const { port } = server.address() as AddressInfo;
		assert.equal(
			(await readAgents(publicRepos, `http://127.0.0.1:${port}`)).bridge,
			"offline",
		);
	} finally {
		server.close();
	}
});

test("the recorded bridge answers read as online with mapped agents", async () => {
	const server = createServer((req, res) => {
		const body =
			req.url === "/api/snapshot"
				? fixture("agents.snapshot.fixture.json")
				: fixture("agents.activity.fixture.json");
		res.writeHead(200, { "content-type": "application/json" }).end(body);
	}).listen(0, "127.0.0.1");
	await new Promise((r) => server.once("listening", r));
	try {
		const { port } = server.address() as AddressInfo;
		const reading = await readAgents(publicRepos, `http://127.0.0.1:${port}`);
		assert.equal(reading.bridge, "online");
		assert.deepEqual(
			reading.agents.map((a) => [a.agent, a.state]),
			[
				["claude", "working"],
				["pi", "idle"],
				["agy", "idle"],
			],
		);
	} finally {
		server.close();
	}
});
