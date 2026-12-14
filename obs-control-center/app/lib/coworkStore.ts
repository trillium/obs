import { mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { dirname, join } from "node:path";
import { type CoworkState, emptyState } from "./cowork.ts";

// A file, not module memory: the server bundles a route more than once, and
// a restart of the control center must not drop the viewers' tasks mid-stream.
function stateFile(): string {
	return (
		process.env.COWORK_STATE_FILE ??
		join(homedir(), ".local", "state", "obs-control-center", "cowork.json")
	);
}

export function loadState(): CoworkState {
	try {
		const parsed = JSON.parse(readFileSync(stateFile(), "utf-8"));
		if (parsed?.timer?.status && Array.isArray(parsed.tasks)) return parsed;
	} catch {
		// first run or unreadable file: start empty
	}
	return emptyState();
}

export function saveState(state: CoworkState): void {
	const file = stateFile();
	mkdirSync(dirname(file), { recursive: true });
	const tmp = `${file}.tmp`;
	writeFileSync(tmp, JSON.stringify(state));
	renameSync(tmp, file);
}
