import WebSocket from "ws";
import {
	captionTextFrom,
	EVENT_SUBSCRIPTION_INPUTS,
	identifyMessage,
	OBS_WEBSOCKET_CONFIG,
	readObsConfig,
} from "./obsWebsocket.ts";

const RETRY_MS = 3000;

/**
 * Pass each text LocalVocal writes to `source` to `onText`, over one
 * obs-websocket connection opened with the password and port from OBS's own
 * config, so no secret travels in a browser-source URL. Reconnects until the
 * returned function is called.
 */
export function followCaptionSource(
	source: string,
	onText: (text: string) => void,
	configPath = OBS_WEBSOCKET_CONFIG,
): () => void {
	let ws: WebSocket | null = null;
	let retry: ReturnType<typeof setTimeout> | undefined;
	let stopped = false;

	const later = () => {
		if (!stopped) retry = setTimeout(connect, RETRY_MS);
	};

	const connect = async () => {
		const cfg = await readObsConfig(configPath);
		if (!cfg) return later();
		if (stopped) return;
		const socket = new WebSocket(`ws://127.0.0.1:${cfg.port}`);
		ws = socket;
		socket.on("message", async (raw: Buffer) => {
			if (stopped) return;
			let msg: { op: number; d: Record<string, unknown> };
			try {
				msg = JSON.parse(raw.toString());
			} catch {
				return;
			}
			if (msg.op === 0) {
				socket.send(
					JSON.stringify(
						await identifyMessage(
							msg.d,
							cfg.password,
							EVENT_SUBSCRIPTION_INPUTS,
						),
					),
				);
				return;
			}
			const text = captionTextFrom(msg, source);
			if (text !== null) onText(text);
		});
		socket.on("error", () => {});
		socket.on("close", later);
	};
	void connect();

	return () => {
		stopped = true;
		clearTimeout(retry);
		ws?.close();
	};
}
