import { mkdir, readFile, rename, writeFile } from "node:fs/promises";
import { homedir } from "node:os";
import { dirname, join } from "node:path";

export const NOW_MAX_LENGTH = 80;

export function nowFilePath(): string {
	return (
		process.env.OCC_NOW_FILE ??
		join(homedir(), ".local", "state", "obs-control-center", "now.json")
	);
}

export type NowParse =
	| { ok: true; text: string }
	| { ok: false; error: string };

/** One line only: line breaks collapse to spaces so a chat paste cannot stack lines on the overlay. */
export function parseNowText(value: unknown): NowParse {
	if (typeof value !== "string") {
		return { ok: false, error: "text must be a string" };
	}
	const text = value.replace(/\s+/g, " ").trim();
	if ([...text].length > NOW_MAX_LENGTH) {
		return { ok: false, error: `text is over ${NOW_MAX_LENGTH} characters` };
	}
	return { ok: true, text };
}

export async function readNow(
	file = nowFilePath(),
): Promise<{ text: string; updatedAt: string | null }> {
	try {
		const data = JSON.parse(await readFile(file, "utf8"));
		const parsed = parseNowText(data?.text);
		if (parsed.ok) {
			return {
				text: parsed.text,
				updatedAt: typeof data.updatedAt === "string" ? data.updatedAt : null,
			};
		}
	} catch {
		// A missing or unreadable file means nothing is set.
	}
	return { text: "", updatedAt: null };
}

export async function writeNow(text: string, file = nowFilePath()) {
	const state = { text, updatedAt: new Date().toISOString() };
	await mkdir(dirname(file), { recursive: true });
	// Rename keeps a reader from seeing a half-written file.
	const temp = `${file}.${process.pid}.tmp`;
	await writeFile(temp, JSON.stringify(state));
	await rename(temp, file);
	return state;
}

const LOOPBACK = new Set(["127.0.0.1", "::1", "localhost", "[::1]"]);

function hostName(host: string): string {
	return host.startsWith("[")
		? host.slice(0, host.indexOf("]") + 1)
		: host.split(":")[0];
}

/**
 * The control center listens on 0.0.0.0, so a write must come from this
 * machine. The framework gives route handlers no socket peer, so this reads
 * what the request names: its Host must be a loopback name, it must carry no
 * proxy header, and a browser's Origin, when present, must be loopback too.
 * That stops other machines using the LAN address and web pages in a browser;
 * a LAN peer that forges its Host header still gets through.
 */
export function isLoopbackRequest(request: Request): boolean {
	if (
		request.headers.get("x-forwarded-for") ||
		request.headers.get("forwarded")
	) {
		return false;
	}
	const host = request.headers.get("host") ?? new URL(request.url).host;
	if (!LOOPBACK.has(hostName(host))) return false;
	const origin = request.headers.get("origin");
	if (origin) {
		try {
			return LOOPBACK.has(hostName(new URL(origin).host));
		} catch {
			return false;
		}
	}
	return true;
}
