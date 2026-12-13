/** obs-websocket 5.x: the pieces the captions page needs to read one text source. */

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

export async function identifyMessage(hello: Hello, password: string) {
	const d: Record<string, unknown> = {
		rpcVersion: 1,
		eventSubscriptions: EVENT_SUBSCRIPTION_INPUTS,
	};
	if (hello.authentication) {
		d.authentication = await authString(
			password,
			hello.authentication.salt,
			hello.authentication.challenge,
		);
	}
	return { op: 1, d };
}

export function getInputSettingsRequest(inputName: string, requestId: string) {
	return {
		op: 6,
		d: {
			requestType: "GetInputSettings",
			requestId,
			requestData: { inputName },
		},
	};
}

/**
 * The text of `source` carried by a server message, or null when the message
 * is about something else. Covers the reply to GetInputSettings and the
 * InputSettingsChanged event LocalVocal causes each time it rewrites the text.
 */
interface ServerData {
	requestId?: string;
	responseData?: { inputSettings?: { text?: unknown } };
	eventType?: string;
	eventData?: { inputName?: string; inputSettings?: { text?: unknown } };
}

export function captionTextFrom(
	message: { op: number; d: ServerData },
	source: string,
	requestId: string,
): string | null {
	const d = message.d;
	if (message.op === 7 && d.requestId === requestId) {
		const t = d.responseData?.inputSettings?.text;
		return typeof t === "string" ? t : null;
	}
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
