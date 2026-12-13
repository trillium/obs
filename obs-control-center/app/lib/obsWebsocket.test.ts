// Intent: the captions page reads LocalVocal's text over obs-websocket 5.x.
// The auth string expected below was worked out with Python's hashlib from
// password "supersecretpassword", salt "salt123", challenge "challenge456".
import assert from "node:assert/strict";
import { test } from "node:test";
import {
	authString,
	captionTextFrom,
	EVENT_SUBSCRIPTION_INPUTS,
	identifyMessage,
} from "./obsWebsocket.ts";

test("authString follows the obs-websocket 5 challenge response", async () => {
	assert.equal(
		await authString("supersecretpassword", "salt123", "challenge456"),
		"6twMlPBVj3ybvQB4m04DkbGv/NVjl7ed9emm/qfGi0g=",
	);
});

test("identify subscribes to input events and sends auth only when asked", async () => {
	const open = await identifyMessage({}, "ignored");
	assert.deepEqual(open, {
		op: 1,
		d: { rpcVersion: 1, eventSubscriptions: EVENT_SUBSCRIPTION_INPUTS },
	});
	const locked = await identifyMessage(
		{ authentication: { challenge: "challenge456", salt: "salt123" } },
		"supersecretpassword",
	);
	assert.equal(
		(locked.d as { authentication: string }).authentication,
		"6twMlPBVj3ybvQB4m04DkbGv/NVjl7ed9emm/qfGi0g=",
	);
});

test("text comes from the named source's change event and the first reply, nothing else", () => {
	const event = (inputName: string) => ({
		op: 5,
		d: {
			eventType: "InputSettingsChanged",
			eventData: { inputName, inputSettings: { text: "hello there" } },
		},
	});
	assert.equal(
		captionTextFrom(event("LocalVocal Captions"), "LocalVocal Captions", "r"),
		"hello there",
	);
	assert.equal(
		captionTextFrom(event("Other"), "LocalVocal Captions", "r"),
		null,
	);
	const reply = {
		op: 7,
		d: { requestId: "r", responseData: { inputSettings: { text: "first" } } },
	};
	assert.equal(captionTextFrom(reply, "x", "r"), "first");
	assert.equal(captionTextFrom(reply, "x", "other"), null);
});
