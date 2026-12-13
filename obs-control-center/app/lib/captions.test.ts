// Intent: the on-screen captions drop what Talon ran as a command within 2 s
// of the caption, show at most two lines, and let a line go 5 s after its
// last update. History lines use the v2 schema Talon writes to
// command_history.jsonl (the repeat line is copied from a real recording).
import assert from "node:assert/strict";
import { test } from "node:test";
import {
	addCaption,
	type CaptionState,
	commandTime,
	dropTalonCommands,
	emptyCaptions,
	expireCaptions,
} from "./captions.ts";
import { parseCommand } from "./talonHistory.ts";

const REPEAT_LINE =
	'{"version": "2.1", "action_type": "command", "source": "repeat", "timestamp": "2026-12-12T18:03:29.777426", "phrase": "user.pondering_enable", "words": [], "commands": [{"phrase": "user.pondering_enable", "rule": "user.pondering_enable", "code": null, "path": null, "line": null, "captures": []}], "sound": {"name": "tongue_click", "confidence": null}, "context": {"app": {}, "window": {"title": "<none>", "id": 0}, "microphone": "unknown", "mode": ["command"], "tags": [], "hostname": null}, "metadata": {"success": true}}';

function voiceLine(phrase: string, timestamp: string): string {
	return JSON.stringify({
		version: "2.1",
		action_type: "command",
		source: "voice",
		timestamp,
		phrase,
		words: phrase.split(" ").map((text) => ({ text, start: null, end: null })),
		commands: [
			{
				phrase,
				rule: phrase,
				code: null,
				path: null,
				line: null,
				captures: [],
			},
		],
		context: {
			app: { name: "Code" },
			window: {},
			microphone: "RØDE Connect Stream",
			mode: ["command"],
			tags: [],
		},
		metadata: { success: true },
	});
}

const RAN = "2026-12-12T18:10:00.000000";
const T = commandTime(RAN);

function history(...lines: string[]) {
	return lines.flatMap((l) => {
		const c = parseCommand(l);
		return c ? [c] : [];
	});
}

test("a caption that is only a spoken command within 2 s is dropped", () => {
	const h = history(voiceLine("go to definition", RAN));
	assert.equal(dropTalonCommands("Go to definition.", T + 1500, h), "");
	assert.equal(dropTalonCommands("go to definition", T - 1900, h), "");
});

test("the same words outside the 2 s window are kept", () => {
	const h = history(voiceLine("go to definition", RAN));
	assert.equal(
		dropTalonCommands("go to definition", T + 2001, h),
		"go to definition",
	);
});

test("ordinary speech around a command keeps the speech", () => {
	const h = history(voiceLine("save file", RAN));
	assert.equal(
		dropTalonCommands("so now I save file and move on", T, h),
		"so now I and move on",
	);
	assert.equal(
		dropTalonCommands("this is plain speech", T, h),
		"this is plain speech",
	);
});

test("a partial caption of a longer command is dropped", () => {
	const h = history(voiceLine("go to definition", RAN));
	assert.equal(dropTalonCommands("go to", T + 500, h), "");
});

test("a repeat or reverse record, or an unreadable line, hides nothing", () => {
	const h = history(REPEAT_LINE, "not json");
	assert.equal(h.length, 1);
	assert.equal(h[0].kind, "repeat");
	assert.equal(
		dropTalonCommands(
			"user pondering enable",
			commandTime("2026-12-12T18:03:29.777426"),
			h,
		),
		"user pondering enable",
	);
});

function feed(texts: [string, number][]): CaptionState {
	return texts.reduce((s, [t, at]) => addCaption(s, t, at), emptyCaptions);
}

test("a growing sentence replaces its line and a third sentence pushes out the first", () => {
	const growing = feed([
		["hello", 0],
		["hello there", 300],
	]);
	assert.deepEqual(
		growing.lines.map((l) => l.text),
		["hello there"],
	);
	const three = feed([
		["first sentence", 0],
		["second sentence", 1000],
		["third sentence", 2000],
	]);
	assert.deepEqual(
		three.lines.map((l) => l.text),
		["second sentence", "third sentence"],
	);
});

test("a line goes 5 s after its last update, not its first", () => {
	let s = feed([
		["so the next step", 0],
		["so the next step is", 3000],
	]);
	s = expireCaptions(s, 3000 + 4999);
	assert.equal(s.lines.length, 1);
	s = expireCaptions(s, 3000 + 5000);
	assert.equal(s.lines.length, 0);
});

test("blank text adds no line", () => {
	assert.equal(addCaption(emptyCaptions, "   ", 0), emptyCaptions);
});
