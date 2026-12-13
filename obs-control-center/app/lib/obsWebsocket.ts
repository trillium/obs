import { readFile } from "node:fs/promises";

/** obs-websocket 5.x for the control center server: OBS's own config and login, shared by the stream-start read and the caption feed. */

export const OBS_WEBSOCKET_CONFIG =
	"/Users/trilliumsmith/Library/Application Support/obs-studio/plugin_config/obs-websocket/config.json";

/** The port and password OBS itself uses, or null when its config is unreadable. */
export async function readObsConfig(
	path = OBS_WEBSOCKET_CONFIG,
): Promise<{ password: string; port: number } | null> {
	try {
		const cfg = JSON.parse(await readFile(path, "utf8")) as {
			server_password?: string;
			server_port?: number;
		};
		return {
			password: cfg.server_password ?? "",
			port: cfg.server_port ?? 4455,
		};
	} catch {
		return null;
	}
}

/** The Inputs event category, bit 3 of the protocol's event subscription mask. */
export const EVENT_SUBSCRIPTION_INPUTS = 1 << 3;

async function sha256Base64(text: string): Promise<string> {
	const digest = await crypto.subtle.digest(
		"SHA-256",
		new TextEncoder().encode(text),
	);
	return btoa(String.fromCharCode(...new Uint8Array(digest)));
}

/** base64(sha256(base64(sha256(password + salt)) + challenge)), per the protocol. */
export async function authString(
	password: string,
	salt: string,
	challenge: string,
): Promise<string> {
	const secret = await sha256Base64(password + salt);
	return sha256Base64(secret + challenge);
}

export interface Hello {
	authentication?: { challenge: string; salt: string };
}

export async function identifyMessage(
	hello: Hello,
	password: string,
	eventSubscriptions?: number,
) {
	const d: Record<string, unknown> = { rpcVersion: 1 };
	if (eventSubscriptions !== undefined)
		d.eventSubscriptions = eventSubscriptions;
	if (hello.authentication) {
		d.authentication = await authString(
			password,
			hello.authentication.salt,
			hello.authentication.challenge,
		);
	}
	return { op: 1, d };
}

interface ServerData {
	eventType?: string;
	eventData?: { inputName?: string; inputSettings?: { text?: unknown } };
}

/**
 * The text of `source` carried by a server message, or null when the message
 * is about something else: the InputSettingsChanged event LocalVocal causes
 * each time it rewrites the text. The saved text is never read on connect, as
 * it could replay a phrase that was dropped when it was spoken.
 */
export function captionTextFrom(
	message: { op: number; d: ServerData },
	source: string,
): string | null {
	const d = message.d;
	if (
		message.op === 5 &&
		d.eventType === "InputSettingsChanged" &&
		d.eventData?.inputName === source
	) {
		const t = d.eventData.inputSettings?.text;
		return typeof t === "string" ? t : null;
	}
	return null;
}
