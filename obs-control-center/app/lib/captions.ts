import type { CommandSummary } from "./talonHistory.ts";

/** A caption and a Talon command this close in time are the same utterance. */
export const COMMAND_WINDOW_MS = 2000;
/** A line fades out this long after its last update. */
export const FADE_AFTER_MS = 5000;
export const MAX_LINES = 2;

/**
 * `text` is what LocalVocal wrote, unfiltered: the same-line test needs it,
 * since filtering a growing sentence would break the prefix match. `stamps`
 * are the times each update arrived; Talon's history line can land after them.
 */
export interface CaptionLine {
	text: string;
	at: number;
	stamps: number[];
}

export interface CaptionState {
	lines: CaptionLine[];
}

export const emptyCaptions: CaptionState = { lines: [] };

const ONES = [
	"zero",
	"one",
	"two",
	"three",
	"four",
	"five",
	"six",
	"seven",
	"eight",
	"nine",
	"ten",
	"eleven",
	"twelve",
	"thirteen",
	"fourteen",
	"fifteen",
	"sixteen",
	"seventeen",
	"eighteen",
	"nineteen",
];
const TENS = [
	"",
	"",
	"twenty",
	"thirty",
	"forty",
	"fifty",
	"sixty",
	"seventy",
	"eighty",
	"ninety",
];

/** Talon records "twenty"; Whisper writes "20". Both reduce to the spoken form. */
function numberWords(n: number): string[] {
	if (n < 20) return [ONES[n]];
	if (n < 100)
		return n % 10 ? [TENS[Math.floor(n / 10)], ONES[n % 10]] : [TENS[n / 10]];
	const rest = n % 100;
	const head = [ONES[Math.floor(n / 100)], "hundred"];
	return rest ? [...head, ...numberWords(rest)] : head;
}

function tokenWords(token: string): string[] {
	const out: string[] = [];
	for (const w of token
		.toLowerCase()
		.replace(/[^\p{L}\p{N}\s']/gu, " ")
		.split(/\s+/)
		.filter(Boolean)) {
		out.push(...(/^\d{1,3}$/.test(w) ? numberWords(Number(w)) : [w]));
	}
	return out;
}

function words(text: string): string[] {
	return text.split(/\s+/).flatMap(tokenWords);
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
 * Removes the words Talon ran as a spoken command within the window of any of
 * `stamps`. Repeats and reverses are not speech, so they never hide a caption.
 * Returns the remaining text, empty when the whole caption was a command.
 */
export function dropTalonCommands(
	text: string,
	stamps: readonly number[],
	history: readonly CommandSummary[],
	windowMs: number = COMMAND_WINDOW_MS,
): string {
	// Each token keeps the spoken words it stands for, so a digit token
	// ("20") is removed whole when its words ("twenty") are part of a command.
	let tokens = text
		.split(/\s+/)
		.filter(Boolean)
		.map((raw) => ({ raw, words: tokenWords(raw) }));
	for (const cmd of history) {
		if (cmd.kind !== "spoken") continue;
		const ranAt = commandTime(cmd.timestamp);
		if (
			Number.isNaN(ranAt) ||
			!stamps.some((at) => Math.abs(ranAt - at) <= windowMs)
		) {
			continue;
		}
		const spoken = words(cmd.phrase);
		if (spoken.length === 0) continue;
		const flat = tokens.flatMap((t, i) => t.words.map((w) => ({ w, i })));
		const start = indexOfRun(
			flat.map((f) => f.w),
			spoken,
		);
		if (start >= 0) {
			const gone = new Set(
				flat.slice(start, start + spoken.length).map((f) => f.i),
			);
			tokens = tokens.filter((_, i) => !gone.has(i));
			continue;
		}
		// A partial caption of a longer command is still part of that command.
		const own = flat.map((f) => f.w);
		if (own.length > 0 && indexOfRun(spoken, own) >= 0) tokens = [];
	}
	return tokens.map((t) => t.raw).join(" ");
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
	const line = {
		text: clean,
		at,
		stamps: sameLine ? [...last.stamps, at] : [at],
	};
	const lines = sameLine
		? [...state.lines.slice(0, -1), line]
		: [...state.lines, line];
	return { lines };
}

/**
 * What to show now: each line minus Talon commands, lines left empty removed,
 * then the newest two. The cut comes last so a hidden command line never
 * takes a place from a sentence that is shown.
 */
export function visibleLines(
	state: CaptionState,
	history: readonly CommandSummary[],
): { text: string; at: number }[] {
	return state.lines
		.map((l) => ({
			text: dropTalonCommands(l.text, l.stamps, history),
			at: l.at,
		}))
		.filter((l) => l.text !== "")
		.slice(-MAX_LINES);
}

export function expireCaptions(state: CaptionState, now: number): CaptionState {
	const lines = state.lines.filter((l) => now - l.at < FADE_AFTER_MS);
	return lines.length === state.lines.length ? state : { lines };
}
