// Intent: the on-screen captions drop what Talon ran as a command within 2 s
// of the caption, show at most two lines, and let a line go 5 s after its
// last update. History lines use the v1 and v2 schemas Talon writes to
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
	visibleLines,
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

function reverseV1Line(timestamp: string): string {
	return JSON.stringify({
		command: { trigger: "go", rule: null, display: "go back" },
		phrase: { words: ["go", "back"], text: "go back" },
		opposite: { exists: true, trigger: "reverse", reversible: true },
		context: { app: { name: "Code" } },
		timestamp,
		metadata: { success: true },
	});
}

function reverseV2Line(timestamp: string): string {
	return voiceLine("go back", timestamp).replace('"voice"', '"reverse"');
}

function history(...lines: string[]) {
	return lines.flatMap((l) => {
		const c = parseCommand(l);
		return c ? [c] : [];
	});
}

test("a caption that is only a spoken command within 2 s is dropped", () => {
	const h = history(voiceLine("go to definition", RAN));
	assert.equal(dropTalonCommands("Go to definition.", [T + 1500], h), "");
	assert.equal(dropTalonCommands("go to definition", [T - 1900], h), "");
});

test("the same words outside the 2 s window are kept", () => {
	const h = history(voiceLine("go to definition", RAN));
	assert.equal(
		dropTalonCommands("go to definition", [T + 2001], h),
		"go to definition",
	);
});

test("ordinary speech around a command keeps the speech", () => {
	const h = history(voiceLine("save file", RAN));
	assert.equal(
		dropTalonCommands("so now I save file and move on", [T], h),
		"so now I and move on",
	);
	assert.equal(
		dropTalonCommands("this is plain speech", [T], h),
		"this is plain speech",
	);
});

test("a partial caption of a longer command is dropped", () => {
	const h = history(voiceLine("go to definition", RAN));
	assert.equal(dropTalonCommands("go to", [T + 500], h), "");
});

test("Whisper digits match the number words Talon records", () => {
	const h = history(
		voiceLine("go line twenty", RAN),
		voiceLine("tab three", RAN),
		voiceLine("go line one hundred twenty one", RAN),
	);
	assert.equal(dropTalonCommands("Go line 20.", [T], h), "");
	assert.equal(dropTalonCommands("tab 3", [T], h), "");
	assert.equal(dropTalonCommands("Go line 121.", [T], h), "");
	assert.equal(dropTalonCommands("I have 20 tabs", [T], h), "I have 20 tabs");
});

test("repeat and reverse records, and an unreadable line, hide nothing", () => {
	const h = history(
		REPEAT_LINE,
		reverseV2Line(RAN),
		reverseV1Line(RAN),
		"not json",
	);
	assert.deepEqual(
		h.map((c) => c.kind),
		["repeat", "reverse", "reverse"],
	);
	const REPEAT_AT = commandTime("2026-12-12T18:03:29.777426");
	assert.equal(
		dropTalonCommands("user pondering enable", [REPEAT_AT], h),
		"user pondering enable",
	);
	assert.equal(dropTalonCommands("go back", [T], h), "go back");
});

function feed(texts: [string, number][]): CaptionState {
	return texts.reduce((s, [t, at]) => addCaption(s, t, at), emptyCaptions);
}

const shown = (s: CaptionState, h: ReturnType<typeof history>) =>
	visibleLines(s, h).map((l) => l.text);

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
	assert.deepEqual(shown(three, []), ["second sentence", "third sentence"]);
});

test("a command stays out of a sentence that keeps growing past 2 s", () => {
	const h = history(voiceLine("save file", RAN));
	const s = feed([
		["save", T],
		["save file", T + 900],
		["save file and", T + 2600],
		["save file and move on", T + 3400],
	]);
	assert.deepEqual(shown(s, h), ["and move on"]);
});

test("a caption shown before Talon's history line arrives is removed once it does", () => {
	const s = feed([
		["save file", T + 100],
		["save file", T + 600],
	]);
	assert.deepEqual(shown(s, []), ["save file"]);
	assert.deepEqual(shown(s, history(voiceLine("save file", RAN))), []);
});

test("a line made only of a command takes no place on screen", () => {
	const h = history(voiceLine("save file", RAN));
	const s = feed([
		["first sentence", T - 3000],
		["save file", T],
		["so that is done", T + 4000],
	]);
	assert.deepEqual(shown(s, h), ["first sentence", "so that is done"]);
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
