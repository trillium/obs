// Intent: the control center server, not the browser, holds the obs-websocket
// login, using the password in OBS's own config (review of the captions page).
import assert from "node:assert/strict";
import { mkdtemp, writeFile } from "node:fs/promises";
import type { AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { WebSocketServer } from "ws";
import { followCaptionSource } from "./captionFeed.ts";

test("logs in with the password from OBS's config and relays only the named source's text", async () => {
	const wss = new WebSocketServer({ port: 0, host: "127.0.0.1" });
	const identified = new Promise<{
		d: { authentication?: string; eventSubscriptions?: number };
	}>((res) => {
		wss.on("connection", (sock) => {
			sock.send(
				JSON.stringify({
					op: 0,
					d: { authentication: { challenge: "challenge456", salt: "salt123" } },
				}),
			);
			sock.on("message", (raw) => {
				const msg = JSON.parse(raw.toString());
				if (msg.op !== 1) return;
				res(msg);
				const change = (inputName: string, text: string) =>
					JSON.stringify({
						op: 5,
						d: {
							eventType: "InputSettingsChanged",
							eventData: { inputName, inputSettings: { text } },
						},
					});
				sock.send(change("Other", "not this"));
				sock.send(change("LocalVocal Captions", "hello there"));
			});
		});
	});
	const dir = await mkdtemp(join(tmpdir(), "obsws-"));
	const cfg = join(dir, "config.json");
	await writeFile(
		cfg,
		JSON.stringify({
			server_password: "supersecretpassword",
			server_port: (wss.address() as AddressInfo).port,
		}),
	);
	const text = new Promise<string>((res) => {
		const stop = followCaptionSource(
			"LocalVocal Captions",
			(t) => {
				stop();
				res(t);
			},
			cfg,
		);
	});
	assert.equal(await text, "hello there");
	const identify = await identified;
	assert.equal(
		identify.d.authentication,
		"6twMlPBVj3ybvQB4m04DkbGv/NVjl7ed9emm/qfGi0g=",
	);
	// Inputs is 1 << 3 in the obs-websocket 5 protocol; without it OBS sends no InputSettingsChanged.
	assert.equal(identify.d.eventSubscriptions, 8);
	wss.close();
});

test("nothing is relayed after stop, even when more text is already on the wire", async () => {
	const wss = new WebSocketServer({ port: 0, host: "127.0.0.1" });
	wss.on("connection", (sock) => {
		sock.send(JSON.stringify({ op: 0, d: {} }));
		sock.on("message", () => {
			for (const text of ["one", "two"]) {
				sock.send(
					JSON.stringify({
						op: 5,
						d: {
							eventType: "InputSettingsChanged",
							eventData: {
								inputName: "LocalVocal Captions",
								inputSettings: { text },
							},
						},
					}),
				);
			}
		});
	});
	const dir = await mkdtemp(join(tmpdir(), "obsws-"));
	const cfg = join(dir, "config.json");
	await writeFile(
		cfg,
		JSON.stringify({ server_port: (wss.address() as AddressInfo).port }),
	);
	const seen: string[] = [];
	const stop = followCaptionSource(
		"LocalVocal Captions",
		(t) => {
			seen.push(t);
			stop();
		},
		cfg,
	);
	await new Promise((r) => setTimeout(r, 300));
	assert.deepEqual(seen, ["one"]);
	wss.close();
});
