// Intent: the co-working timer is 50 minutes of work then 10 of break, driven
// by !timer start|pause|stop for the streamer and mods; the chat task list takes
// !task, !done, !drop, !mytask and !clear, holds at most 10 rows and is cleared
// at stream start. Time is passed in as a number, so no test waits.
import assert from "node:assert/strict";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { GET, POST } from "../api/cowork/route.ts";
import {
	apply,
	BREAK_MS,
	type CoworkState,
	colorFor,
	emptyState,
	MAX_TASKS,
	tick,
	WORK_MS,
} from "./cowork.ts";

const MIN = 60 * 1000;
const T0 = Date.UTC(2026, 11, 10, 18, 0, 0);

function run(state: CoworkState, action: string, now: number) {
	const out = apply(state, { action }, now);
	assert.ok(out, `${action} was refused`);
	return out;
}

function say(
	state: CoworkState,
	action: string,
	user: string,
	text?: string,
	color?: string,
) {
	const out = apply(state, { action, user, name: user, text, color }, T0);
	assert.ok(out, `${action} by ${user} was refused`);
	return out;
}

test("a started sprint is 50 minutes of work and then a 10 minute break", () => {
	const s = run(emptyState(), "start", T0).state;
	assert.deepEqual(s.timer, {
		status: "running",
		phase: "work",
		endsAt: T0 + 50 * MIN,
		sprints: 0,
	});

	assert.equal(tick(s.timer, T0 + 50 * MIN - 1).status, "running");
	assert.equal(
		(tick(s.timer, T0 + 50 * MIN - 1) as { phase: string }).phase,
		"work",
	);

	const atBreak = tick(s.timer, T0 + 50 * MIN);
	assert.deepEqual(atBreak, {
		status: "running",
		phase: "break",
		endsAt: T0 + 60 * MIN,
		sprints: 1,
	});

	const nextWork = tick(s.timer, T0 + 60 * MIN);
	assert.deepEqual(nextWork, {
		status: "running",
		phase: "work",
		endsAt: T0 + 110 * MIN,
		sprints: 1,
	});
	assert.equal(WORK_MS, 50 * MIN);
	assert.equal(BREAK_MS, 10 * MIN);
});

test("a late reading lands in the right phase without stretching the cycle", () => {
	const s = run(emptyState(), "start", T0).state;
	// 3 h 5 min in: work 0-50, break 50-60, work 60-110, break 110-120, work 120-170, break 170-180, work 180-230
	const late = tick(s.timer, T0 + 185 * MIN);
	assert.deepEqual(late, {
		status: "running",
		phase: "work",
		endsAt: T0 + 230 * MIN,
		sprints: 3,
	});
});

test("pause freezes the time left and start resumes it", () => {
	let s = run(emptyState(), "start", T0).state;
	s = run(s, "pause", T0 + 20 * MIN).state;
	assert.deepEqual(s.timer, {
		status: "paused",
		phase: "work",
		remainingMs: 30 * MIN,
		sprints: 0,
	});
	// An hour paused changes nothing.
	assert.equal(tick(s.timer, T0 + 80 * MIN), s.timer);

	s = run(s, "start", T0 + 80 * MIN).state;
	assert.deepEqual(s.timer, {
		status: "running",
		phase: "work",
		endsAt: T0 + 110 * MIN,
		sprints: 0,
	});
});

test("pausing during a break that already began pauses the break", () => {
	let s = run(emptyState(), "start", T0).state;
	s = run(s, "pause", T0 + 55 * MIN).state;
	assert.deepEqual(s.timer, {
		status: "paused",
		phase: "break",
		remainingMs: 5 * MIN,
		sprints: 1,
	});
});

test("stop ends the sprint and a new start begins a fresh work phase", () => {
	let s = run(emptyState(), "start", T0).state;
	s = run(s, "stop", T0 + 10 * MIN).state;
	assert.equal(s.timer.status, "idle");
	s = run(s, "start", T0 + 12 * MIN).state;
	assert.deepEqual(s.timer, {
		status: "running",
		phase: "work",
		endsAt: T0 + 62 * MIN,
		sprints: 0,
	});
});

test("a new sprint counts its own finished work phases, not the stream's total", () => {
	let s = run(emptyState(), "start", T0).state;
	const first = run(s, "stop", T0 + 55 * MIN);
	assert.match(first.reply, /after 1 finished work phase\./);
	s = run(first.state, "start", T0 + 60 * MIN).state;
	const second = run(s, "stop", T0 + 70 * MIN);
	assert.match(second.reply, /after 0 finished work phases\./);
});

test("start while running, pause while idle and stop while idle change nothing", () => {
	const running = run(emptyState(), "start", T0).state;
	assert.deepEqual(run(running, "start", T0 + MIN).state, running);
	assert.deepEqual(run(emptyState(), "pause", T0).state, emptyState());
	assert.deepEqual(run(emptyState(), "stop", T0).state, emptyState());
});

test("!task adds a viewer's task, in the order viewers arrived", () => {
	let s = say(emptyState(), "task", "ana", "write the intro").state;
	s = say(s, "task", "bo", "fix the build").state;
	assert.deepEqual(
		s.tasks.map((t) => [t.user, t.text]),
		[
			["ana", "write the intro"],
			["bo", "fix the build"],
		],
	);
});

test("!task from a viewer who has one replaces it in place", () => {
	let s = say(emptyState(), "task", "ana", "write the intro").state;
	s = say(s, "task", "bo", "fix the build").state;
	const out = say(s, "task", "Ana", "write the outro");
	assert.deepEqual(
		out.state.tasks.map((t) => [t.user, t.text]),
		[
			["ana", "write the outro"],
			["bo", "fix the build"],
		],
	);
	assert.match(out.reply, /updated/);
});

test("!task with no text asks for text and adds nothing", () => {
	const out = say(emptyState(), "task", "ana", "   ");
	assert.equal(out.state.tasks.length, 0);
	assert.match(out.reply, /!task <text>/);
});

test("the list holds 10 rows: an 11th viewer is told it is full, a viewer with a task can still replace theirs", () => {
	let s = emptyState();
	for (let i = 1; i <= MAX_TASKS; i++)
		s = say(s, "task", `viewer${i}`, `job ${i}`).state;
	assert.equal(s.tasks.length, 10);

	const full = say(s, "task", "viewer11", "one too many");
	assert.equal(full.state.tasks.length, 10);
	assert.ok(!full.state.tasks.some((t) => t.user === "viewer11"));
	assert.match(full.reply, /full/);

	const replaced = say(s, "task", "viewer3", "new job");
	assert.equal(replaced.state.tasks.length, 10);
	assert.equal(replaced.state.tasks[2].text, "new job");

	const freed = say(full.state, "done", "viewer1");
	const retry = say(freed.state, "task", "viewer11", "now it fits");
	assert.equal(retry.state.tasks.at(-1)?.user, "viewer11");
});

test("!done removes the viewer's task and says it was finished", () => {
	const s = say(emptyState(), "task", "ana", "write the intro").state;
	const out = say(s, "done", "ana");
	assert.equal(out.state.tasks.length, 0);
	assert.match(out.reply, /finished: write the intro/);
});

test("!drop removes the viewer's task and says it was dropped", () => {
	const s = say(emptyState(), "task", "ana", "write the intro").state;
	const out = say(s, "drop", "ana");
	assert.equal(out.state.tasks.length, 0);
	assert.match(out.reply, /dropped: write the intro/);
});

test("!done and !drop with no task leave the others' tasks alone", () => {
	const s = say(emptyState(), "task", "bo", "fix the build").state;
	for (const action of ["done", "drop"]) {
		const out = say(s, action, "ana");
		assert.deepEqual(out.state.tasks, s.tasks);
		assert.match(out.reply, /no task/);
	}
});

test("!mytask shows the viewer's own task and changes nothing", () => {
	const s = say(emptyState(), "task", "ana", "write the intro").state;
	const mine = say(s, "mytask", "ana");
	assert.match(mine.reply, /write the intro/);
	assert.deepEqual(mine.state, s);
	assert.match(say(s, "mytask", "bo").reply, /no task/);
});

test("!clear empties the list and leaves the timer running", () => {
	let s = run(emptyState(), "start", T0).state;
	s = say(s, "task", "ana", "write the intro").state;
	s = say(s, "task", "bo", "fix the build").state;
	const out = run(s, "clear", T0);
	assert.equal(out.state.tasks.length, 0);
	assert.equal(out.state.timer.status, "running");
});

test("stream start clears the list and stops a sprint left from before", () => {
	let s = run(emptyState(), "start", T0).state;
	s = say(s, "task", "ana", "write the intro").state;
	const out = run(s, "reset", T0 + 5 * MIN);
	assert.deepEqual(out.state, emptyState());
});

test("a name keeps its Twitch chat color; without a valid one it gets the same color every time", () => {
	const s = say(emptyState(), "task", "ana", "x", "#1E90FF").state;
	assert.equal(s.tasks[0].color, "#1e90ff");
	assert.equal(colorFor("bo", undefined), colorFor("bo", "not a color"));
	assert.match(colorFor("bo", undefined), /^#[0-9a-f]{6}$/);
});

test("task text is flattened to one line and cut at 80 characters", () => {
	const s = say(
		emptyState(),
		"task",
		"ana",
		`a\n\n b ${"x".repeat(200)}`,
	).state;
	assert.ok(s.tasks[0].text.startsWith("a b xxx"));
	assert.equal(s.tasks[0].text.length, 80);
});

test("a viewer command with no user, or an unknown action, is refused", () => {
	assert.equal(apply(emptyState(), { action: "task", text: "x" }, T0), null);
	assert.equal(apply(emptyState(), { action: "explode" }, T0), null);
});

test("/api/cowork: Firebot's query-string POST runs a command and GET returns the list", async () => {
	const dir = await mkdtemp(join(tmpdir(), "cowork-"));
	process.env.COWORK_STATE_FILE = join(dir, "state.json");
	try {
		const post = (qs: string) =>
			POST(
				new Request(`http://localhost/api/cowork?${qs}&format=text`, {
					method: "POST",
				}),
			);

		const added = await post(
			"action=task&user=ana&name=Ana&text=say%20%22hi%22%20%26%20go",
		);
		assert.match(await added.text(), /Ana, task added: say "hi" & go/);
		assert.equal(
			await (await post("action=start")).text(),
			"Sprint started: 50 minutes of work, then a 10 minute break.",
		);

		const state = await (await GET()).json();
		assert.equal(state.tasks[0].text, 'say "hi" & go');
		assert.equal(state.timer.status, "running");
		assert.equal(state.timer.phase, "work");

		const post2 = (headers: Record<string, string>) =>
			POST(
				new Request("http://localhost:7400/api/cowork?action=clear", {
					method: "POST",
					headers: { host: "localhost:7400", ...headers },
				}),
			);
		assert.equal((await post2({ origin: "https://evil.example" })).status, 403);
		assert.equal((await post2({ origin: "not a url" })).status, 403);
		assert.equal(
			(await (await GET()).json()).tasks.length,
			1,
			"refused calls changed nothing",
		);
		assert.equal(
			(await post2({ origin: "http://localhost:7400" })).status,
			200,
		);
		const after = await (await GET()).json();
		assert.equal(after.tasks.length, 0, "the same-origin clear ran");

		const bad = await POST(
			new Request("http://localhost/api/cowork?action=nope", {
				method: "POST",
			}),
		);
		assert.equal(bad.status, 400);
	} finally {
		delete process.env.COWORK_STATE_FILE;
		await rm(dir, { recursive: true });
	}
});
