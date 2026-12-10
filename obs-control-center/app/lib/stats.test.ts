// Regression test for the Session Counters overlay always showing lifetime
// totals during a live stream: getStreamStart sent GetStreamStatus before
// Identify, and obs-websocket closes such a connection with 4007, so the
// stream start was never read.
import assert from "node:assert/strict";
import { createHash, randomBytes } from "node:crypto";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import type { AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { WebSocketServer } from "ws";
import { getStreamStart } from "./stats.ts";

const PASSWORD = "stand-in-password";
const STREAM_DURATION_MS = 25 * 60 * 1000;

/** protocol.md, "Creating an authentication string". */
function expectedAuthentication(salt: string, challenge: string): string {
	const secret = createHash("sha256")
		.update(PASSWORD + salt)
		.digest("base64");
	return createHash("sha256")
		.update(secret + challenge)
		.digest("base64");
}

interface ClientMessage {
	op: number;
	d?: { authentication?: string; requestType?: string; requestId?: string };
}

/**
 * Stands in for obs-websocket 5.x on a live stream, enforcing its documented
 * handshake: Hello with a fresh salt and challenge, then Identify with the
 * matching authentication string, then Identified; any other message before
 * Identified closes with 4007.
 */
async function startLiveObs() {
	const received: number[] = [];
	const server = new WebSocketServer({ host: "127.0.0.1", port: 0 });
	await new Promise<void>((resolve) => server.once("listening", resolve));

	server.on("connection", (ws) => {
		let identified = false;
		const salt = randomBytes(32).toString("base64");
		const challenge = randomBytes(32).toString("base64");
		ws.send(
			JSON.stringify({
				op: 0,
				d: {
					obsStudioVersion: "32.2.1",
					obsWebSocketVersion: "5.7.4",
					rpcVersion: 1,
					authentication: { challenge, salt },
				},
			}),
		);
		ws.on("message", (raw) => {
			const msg = JSON.parse(raw.toString()) as ClientMessage;
			received.push(msg.op);
			if (!identified) {
				if (msg.op !== 1) {
					ws.close(
						4007,
						"You attempted to send a non-Identify message while not identified.",
					);
					return;
				}
				if (msg.d?.authentication !== expectedAuthentication(salt, challenge)) {
					ws.close(4009, "Authentication failed.");
					return;
				}
				identified = true;
				ws.send(JSON.stringify({ op: 2, d: { negotiatedRpcVersion: 1 } }));
				return;
			}
			if (msg.op === 6 && msg.d?.requestType === "GetStreamStatus") {
				ws.send(
					JSON.stringify({
						op: 7,
						d: {
							requestType: "GetStreamStatus",
							requestId: msg.d.requestId,
							requestStatus: { result: true, code: 100 },
							responseData: {
								outputActive: true,
								outputReconnecting: false,
								outputTimecode: "00:25:00.000",
								outputDuration: STREAM_DURATION_MS,
								outputCongestion: 0,
								outputBytes: 1125000000,
								outputSkippedFrames: 0,
								outputTotalFrames: 45000,
							},
						},
					}),
				);
			}
		});
	});

	const { port } = server.address() as AddressInfo;
	return { port, received, close: () => server.close() };
}

test("reads the live stream's start from OBS after identifying", async () => {
	const obs = await startLiveObs();
	const dir = await mkdtemp(join(tmpdir(), "obs-websocket-config-"));
	const configPath = join(dir, "config.json");
	await writeFile(
		configPath,
		JSON.stringify({ server_password: PASSWORD, server_port: obs.port }),
	);

	try {
		const before = Date.now();
		const start = await getStreamStart(configPath);
		const after = Date.now();

		assert.deepEqual(obs.received, [1, 6], "Identify, then GetStreamStatus");
		assert.ok(start instanceof Date, "a live stream has a start time");
		assert.ok(start.getTime() >= before - STREAM_DURATION_MS);
		assert.ok(start.getTime() <= after - STREAM_DURATION_MS);
	} finally {
		obs.close();
		await rm(dir, { recursive: true, force: true });
	}
});
