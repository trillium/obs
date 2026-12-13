// Intent: the control center server's caption feed reads LocalVocal's text over obs-websocket 5.x.
// The auth string expected below was worked out with Python's hashlib from
// password "supersecretpassword", salt "salt123", challenge "challenge456".
import assert from "node:assert/strict";
import { test } from "node:test";
import {
	authString,
	captionTextFrom,
	identifyMessage,
} from "./obsWebsocket.ts";

test("authString follows the obs-websocket 5 challenge response", async () => {
	assert.equal(
		await authString("supersecretpassword", "salt123", "challenge456"),
		"6twMlPBVj3ybvQB4m04DkbGv/NVjl7ed9emm/qfGi0g=",
	);
});

test("identify subscribes to input events and sends auth only when asked", async () => {
	const open = await identifyMessage({}, "ignored", 8);
	assert.deepEqual(open, {
		op: 1,
		d: { rpcVersion: 1, eventSubscriptions: 8 },
	});
	const locked = await identifyMessage(
		{ authentication: { challenge: "challenge456", salt: "salt123" } },
		"supersecretpassword",
		8,
	);
	assert.equal(
		(locked.d as { authentication: string }).authentication,
		"6twMlPBVj3ybvQB4m04DkbGv/NVjl7ed9emm/qfGi0g=",
	);
});

test("text comes only from the named source's change event", () => {
	const event = (inputName: string) => ({
		op: 5,
		d: {
			eventType: "InputSettingsChanged",
			eventData: { inputName, inputSettings: { text: "hello there" } },
		},
	});
	assert.equal(
		captionTextFrom(event("LocalVocal Captions"), "LocalVocal Captions"),
		"hello there",
	);
	assert.equal(captionTextFrom(event("Other"), "LocalVocal Captions"), null);
});

test("a saved-text reply to a settings read is never shown as a caption", () => {
	const reply: { op: number; d: Record<string, unknown> } = {
		op: 7,
		d: { requestId: "r", responseData: { inputSettings: { text: "old" } } },
	};
	assert.equal(captionTextFrom(reply, "x"), null);
});
