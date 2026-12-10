import type { Toast } from "./types.ts";

export const CHAT_INTERVAL_MS = 60_000;

export interface ChatOptions {
	enabled: boolean;
	/** Firebot's local API origin. */
	firebotUrl: string;
	fetch?: typeof fetch;
	now?: () => number;
}

/**
 * Posts one chat line through Firebot's local API for releases and merged
 * pull requests, at most one per CHAT_INTERVAL_MS. Returns whether it posted.
 * Failure to reach Firebot is swallowed: a missing chat line must never stop
 * the toasts.
 */
export function createChatPoster(options: ChatOptions) {
	const doFetch = options.fetch ?? fetch;
	const now = options.now ?? Date.now;
	let lastPost = Number.NEGATIVE_INFINITY;

	return async function post(toast: Toast): Promise<boolean> {
		if (!options.enabled) return false;
		if (toast.kind !== "release" && toast.kind !== "merge") return false;
		if (now() - lastPost < CHAT_INTERVAL_MS) return false;
		// Claim the slot before awaiting so concurrent calls cannot double-post.
		lastPost = now();
		try {
			const res = await doFetch(`${options.firebotUrl}/api/v1/effects`, {
				method: "POST",
				headers: { "content-type": "application/json" },
				body: JSON.stringify({
					effects: {
						id: "github-events-chat",
						list: [
							{
								type: "firebot:chat",
								message: `${toast.title} (${toast.repo}) ${toast.url}`,
								chatter: "Streamer",
							},
						],
					},
				}),
			});
			return res.ok;
		} catch {
			return false;
		}
	};
}
