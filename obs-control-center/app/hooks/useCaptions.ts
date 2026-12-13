import { useEffect, useRef, useState } from "react";
import {
	addCaption,
	type CaptionState,
	dropTalonCommands,
	emptyCaptions,
	expireCaptions,
} from "../lib/captions";
import {
	captionTextFrom,
	getInputSettingsRequest,
	identifyMessage,
} from "../lib/obsWebsocket";
import { type Command, useCommandHistory } from "./useCommandHistory";

export interface CaptionsConfig {
	url: string;
	password: string;
	source: string;
}

const REQUEST_ID = "captions-initial";
const RETRY_MS = 3000;

/** Lines of LocalVocal's text, minus what Talon ran as commands, aged out after 5 s. */
export function useCaptions(config: CaptionsConfig): CaptionState {
	const [state, setState] = useState<CaptionState>(emptyCaptions);
	const history = useCommandHistory(20);
	// The socket outlives renders, so it reads the newest history through a ref.
	const getHistory = useRef<Command[]>([]);
	getHistory.current = history;

	useEffect(() => {
		let ws: WebSocket | null = null;
		let retry: ReturnType<typeof setTimeout> | undefined;
		let closed = false;

		const connect = () => {
			ws = new WebSocket(config.url);
			ws.onmessage = async (ev) => {
				const msg = JSON.parse(String(ev.data));
				if (msg.op === 0) {
					ws?.send(
						JSON.stringify(await identifyMessage(msg.d, config.password)),
					);
				} else if (msg.op === 2) {
					ws?.send(
						JSON.stringify(getInputSettingsRequest(config.source, REQUEST_ID)),
					);
				}
				const text = captionTextFrom(msg, config.source, REQUEST_ID);
				if (text === null) return;
				const now = Date.now();
				const kept = dropTalonCommands(text, now, getHistory.current);
				setState((s) => addCaption(s, kept, now));
			};
			ws.onclose = () => {
				if (!closed) retry = setTimeout(connect, RETRY_MS);
			};
		};
		connect();
		return () => {
			closed = true;
			clearTimeout(retry);
			ws?.close();
		};
	}, [config.url, config.password, config.source]);

	useEffect(() => {
		const id = setInterval(
			() => setState((s) => expireCaptions(s, Date.now())),
			250,
		);
		return () => clearInterval(id);
	}, []);

	return state;
}
