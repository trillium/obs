import type { CommandSummary } from "./talonHistory.ts";

/** A caption and a Talon command this close in time are the same utterance. */
export const COMMAND_WINDOW_MS = 2000;
/** A line fades out this long after its last update. */
export const FADE_AFTER_MS = 5000;
export const MAX_LINES = 2;

export interface CaptionLine {
	text: string;
	at: number;
}

export interface CaptionState {
	lines: CaptionLine[];
}

export const emptyCaptions: CaptionState = { lines: [] };

function words(text: string): string[] {
	return text
		.toLowerCase()
		.replace(/[^\p{L}\p{N}\s']/gu, " ")
		.split(/\s+/)
		.filter(Boolean);
}

function indexOfRun(haystack: string[], needle: string[]): number {
	if (needle.length === 0) return -1;
	for (let i = 0; i + needle.length <= haystack.length; i++) {
		if (needle.every((w, j) => haystack[i + j] === w)) return i;
	}
	return -1;
}

/**
 * Talon records a timestamp without a zone, in the local time of the machine
 * that runs it; the control center runs on that machine, so read it as local.
 */
export function commandTime(timestamp: string): number {
	return new Date(timestamp).getTime();
}

/**
 * Removes the words Talon ran as a spoken command within the window of `at`.
 * Repeats and reverses are not speech, so they never hide a caption. Returns
 * the remaining text, empty when the whole caption was a command.
 */
export function dropTalonCommands(
	text: string,
	at: number,
	history: readonly CommandSummary[],
	windowMs: number = COMMAND_WINDOW_MS,
): string {
	let remaining = text.split(/\s+/).filter(Boolean);
	for (const cmd of history) {
		if (cmd.kind !== "spoken") continue;
		const ranAt = commandTime(cmd.timestamp);
		if (Number.isNaN(ranAt) || Math.abs(ranAt - at) > windowMs) continue;
		const spoken = words(cmd.phrase);
		if (spoken.length === 0) continue;
		const norm = remaining.map((w) => words(w).join(" "));
		const start = indexOfRun(norm, spoken);
		if (start >= 0) {
			remaining = [
				...remaining.slice(0, start),
				...remaining.slice(start + spoken.length),
			];
			continue;
		}
		// A partial caption of a longer command is still part of that command.
		if (
			remaining.length > 0 &&
			indexOfRun(
				spoken,
				norm.filter(Boolean).flatMap((w) => w.split(" ")),
			) >= 0
		) {
			remaining = [];
		}
	}
	return remaining.join(" ");
}

/**
 * LocalVocal rewrites its text source as the sentence grows, so an update that
 * extends or trims the last line replaces it; anything else starts a new line.
 */
export function addCaption(
	state: CaptionState,
	text: string,
	at: number,
): CaptionState {
	const clean = text.trim();
	if (!clean) return state;
	const last = state.lines[state.lines.length - 1];
	const sameLine =
		last && (clean.startsWith(last.text) || last.text.startsWith(clean));
	const lines = sameLine
		? [...state.lines.slice(0, -1), { text: clean, at }]
		: [...state.lines, { text: clean, at }];
	return { lines: lines.slice(-MAX_LINES) };
}

export function expireCaptions(state: CaptionState, now: number): CaptionState {
	const lines = state.lines.filter((l) => now - l.at < FADE_AFTER_MS);
	return lines.length === state.lines.length ? state : { lines };
}
