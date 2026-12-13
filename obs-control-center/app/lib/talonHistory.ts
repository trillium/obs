// v1 schema
export interface CommandRecordV1 {
	version?: string;
	command: { trigger: string; rule: string | null; display: string };
	phrase: { words: string[]; text: string };
	opposite?: { exists: boolean; trigger: string | null; reversible: boolean };
	context: { app: { name: string } };
	timestamp: string;
	metadata: { success: boolean };
}

// v2 schema
interface CaptureEntry {
	phrase: string;
	value: string;
	name: string | null;
}

interface CommandEntry {
	phrase: string;
	rule: string | null;
	code: string | null;
	path: string | null;
	line: number | null;
	captures: CaptureEntry[];
}

export interface CommandRecordV2 {
	version: string;
	action_type: "command";
	timestamp: string;
	phrase: string;
	words: { text: string; start: number | null; end: number | null }[];
	commands: CommandEntry[];
	source?: "voice" | "repeat" | "reverse";
	context: {
		app: { name: string; bundle?: string };
		window: { title?: string; id?: number };
		microphone: string;
		mode: string[];
		tags: string[];
		hostname?: string;
	};
	metadata: { success: boolean };
}

export type CommandKind = "spoken" | "repeat" | "reverse";

export interface CommandSummary {
	phrase: string;
	rule: string;
	app: string;
	timestamp: string;
	success: boolean;
	kind: CommandKind;
	commands: { phrase: string; rule: string }[];
}

function detectKindV2(data: CommandRecordV2): CommandKind {
	if (data.source === "voice") return "spoken";
	if (data.source === "repeat") return "repeat";
	if (data.source === "reverse") return "reverse";
	return "spoken";
}

function detectKindV1(data: CommandRecordV1): CommandKind {
	if (data.command?.rule !== null) return "spoken";
	if (data.opposite?.trigger === "reverse") return "reverse";
	return "repeat";
}

export function parseCommand(line: string): CommandSummary | null {
	try {
		const raw = JSON.parse(line);
		const version = raw.version ?? "";

		if (version.startsWith("2.")) {
			const data = raw as CommandRecordV2;
			return {
				phrase: data.phrase ?? "",
				rule: data.commands?.[0]?.rule ?? data.commands?.[0]?.phrase ?? "",
				app: data.context?.app?.name ?? "",
				timestamp: data.timestamp ?? "",
				success: data.metadata?.success ?? false,
				kind: detectKindV2(data),
				commands: (data.commands ?? []).map((c) => ({
					phrase: c.phrase,
					rule: c.rule ?? c.phrase,
				})),
			};
		}

		// v1 fallback
		const data = raw as CommandRecordV1;
		return {
			phrase: data.phrase?.text ?? "",
			rule: data.command?.display ?? data.command?.rule ?? "",
			app: data.context?.app?.name ?? "",
			timestamp: data.timestamp ?? "",
			success: data.metadata?.success ?? false,
			kind: detectKindV1(data),
			commands: [
				{
					phrase: data.phrase?.text ?? "",
					rule: data.command?.display ?? "",
				},
			],
		};
	} catch {
		return null;
	}
}
