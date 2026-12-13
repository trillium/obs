import { useEffect, useMemo, useState } from "react";
import {
	addCaption,
	type CaptionState,
	emptyCaptions,
	expireCaptions,
	visibleLines,
} from "../lib/captions";
import { captionTextFrom, identifyMessage } from "../lib/obsWebsocket";
import { useCommandHistory } from "./useCommandHistory";

export interface CaptionsConfig {
	url: string;
	password: string;
	source: string;
}

const RETRY_MS = 3000;

/**
 * Lines of LocalVocal's text, minus what Talon ran as commands, aged out after
 * 5 s. The filter runs on every render's history, so a command that Talon
 * logs after its caption arrived still removes it.
 */
export function useCaptions(
	config: CaptionsConfig,
): { text: string; at: number }[] {
	const [state, setState] = useState<CaptionState>(emptyCaptions);
	const history = useCommandHistory(20);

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
				}
				const text = captionTextFrom(msg, config.source);
				if (text !== null) setState((s) => addCaption(s, text, Date.now()));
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

	return useMemo(() => visibleLines(state, history), [state, history]);
}
