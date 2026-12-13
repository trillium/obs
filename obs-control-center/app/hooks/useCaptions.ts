import { useEffect, useMemo, useState } from "react";
import {
	addCaption,
	type CaptionState,
	emptyCaptions,
	expireCaptions,
	visibleLines,
} from "../lib/captions";
import { useCommandHistory } from "./useCommandHistory";

/**
 * Lines of LocalVocal's text, minus what Talon ran as commands, aged out after
 * 5 s. The filter runs on every render's history, so a command that Talon
 * logs after its caption arrived still removes it.
 */
export function useCaptions(
	source: string | null,
): { text: string; at: number }[] {
	const [state, setState] = useState<CaptionState>(emptyCaptions);
	const history = useCommandHistory(20);

	useEffect(() => {
		if (source === null) return;
		const feed = new EventSource(
			`/api/captions?source=${encodeURIComponent(source)}`,
		);
		feed.onmessage = (ev) => {
			const { text } = JSON.parse(ev.data) as { text: string };
			setState((s) => addCaption(s, text, Date.now()));
		};
		return () => feed.close();
	}, [source]);

	useEffect(() => {
		const id = setInterval(
			() => setState((s) => expireCaptions(s, Date.now())),
			250,
		);
		return () => clearInterval(id);
	}, []);

	return useMemo(() => visibleLines(state, history), [state, history]);
}
