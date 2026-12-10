// Intent: the OBS-22 agent-overlay plan, part 7 -- each agent shows as working,
// waiting or idle, and a project name appears only when its GitHub repo is
// public (the captain's "public-only" answer). The fixtures are a recorded
// herdr bridge /api/snapshot and /api/agent-activity, with workspace names,
// folders and pane titles replaced by stand-ins.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import {
	type Activity,
	mapAgents,
	mapStatus,
	type Snapshot,
} from "./agents.ts";

const read = (name: string) =>
	JSON.parse(readFileSync(new URL(name, import.meta.url), "utf8"));
const snapshot: Snapshot = read("agents.snapshot.fixture.json");
const activity: Activity = read("agents.activity.fixture.json");

test("herdr statuses map to working, waiting and idle", () => {
	assert.equal(mapStatus("working"), "working");
	assert.equal(mapStatus("blocked"), "waiting");
	assert.equal(mapStatus("done"), "waiting");
	assert.equal(mapStatus("idle"), "idle");
	assert.equal(mapStatus("unknown"), "idle");
	assert.equal(mapStatus(undefined), "idle");
});

test("the recorded snapshot gives one line per agent, busiest pane first", () => {
	const lines = mapAgents(snapshot, activity, new Set(["obs"]));
	// claude has three panes: done, done and working. Both bridge endpoints report the
	// same live status; the recorded snapshot and activity feed differ only because
	// they were read at different moments.
	assert.deepEqual(
		lines.map((l) => [l.agent, l.state]),
		[
			["claude", "working"],
			["pi", "idle"],
			["agy", "idle"],
		],
	);
});

test("the snapshot's own status is used when the activity feed has no record", () => {
	const lines = mapAgents(snapshot, {}, new Set());
	assert.deepEqual(
		lines.map((l) => [l.agent, l.state]),
		[
			["claude", "waiting"],
			["pi", "idle"],
			["agy", "idle"],
		],
	);
});

test("a project name shows only when its repo is public", () => {
	const lines = mapAgents(snapshot, activity, new Set(["obs"]));
	assert.deepEqual(
		lines.map((l) => l.project),
		["obs", "obs", null],
	);
	// "client-portal" is a recorded workspace that is not a public repo.
	const none = mapAgents(snapshot, activity, new Set(["unrelated"]));
	assert.deepEqual(
		none.map((l) => l.project),
		[null, null, null],
	);
});

test("no names at all when no public list is given", () => {
	assert.ok(
		mapAgents(snapshot, activity, null).every((l) => l.project === null),
	);
});

test("matching ignores case but shows the repo's own spelling", () => {
	const [claude] = mapAgents(snapshot, activity, new Set(["OBS"]));
	assert.equal(claude.project, "OBS");
});

test("nothing from the bridge but agent, state and a public name reaches the output", () => {
	const lines = mapAgents(
		snapshot,
		activity,
		new Set(["obs", "client-portal"]),
	);
	const text = JSON.stringify(lines);
	for (const secret of [
		"SECRET",
		"sk-test",
		"/Users",
		".env",
		"captain",
		"wY5",
		"term_",
	]) {
		assert.ok(!text.includes(secret), `output leaks ${secret}`);
	}
	for (const line of lines) {
		assert.deepEqual(Object.keys(line).sort(), ["agent", "project", "state"]);
	}
});

test("panes that run no known agent are ignored", () => {
	const lines = mapAgents(
		{ panes: [{ pane_id: "a", agent: "vim", agent_status: "working" }] },
		{},
		new Set(),
	);
	assert.ok(lines.every((l) => l.state === "idle"));
});
