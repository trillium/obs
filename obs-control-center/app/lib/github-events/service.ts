import { createChatPoster } from "./chat.ts";
import { GithubPoller } from "./poller.ts";
import type { Toast } from "./types.ts";

const KEEP = 50;

interface Service {
	toasts: Toast[];
	tick: () => Promise<void>;
}

const g = globalThis as { __githubEvents?: Service | null };

/**
 * One poller per server process. Configured by GITHUB_USER (required),
 * GITHUB_TOKEN (optional read-only), FIREBOT_URL (default
 * http://127.0.0.1:7472) and GITHUB_CHAT=1 to allow chat lines.
 * Returns null when GITHUB_USER is unset.
 */
export function getService(): Service | null {
	if (g.__githubEvents !== undefined) return g.__githubEvents;
	const user = process.env.GITHUB_USER;
	if (!user) {
		g.__githubEvents = null;
		return null;
	}
	const poller = new GithubPoller({ user, token: process.env.GITHUB_TOKEN });
	const chat = createChatPoster({
		enabled: process.env.GITHUB_CHAT === "1",
		firebotUrl: process.env.FIREBOT_URL ?? "http://127.0.0.1:7472",
	});
	const service: Service = {
		toasts: [],
		async tick() {
			for (const toast of await poller.poll()) {
				service.toasts.push(toast);
				service.toasts = service.toasts.slice(-KEEP);
				await chat(toast);
			}
		},
	};
	g.__githubEvents = service;
	setInterval(() => void service.tick(), 15_000).unref();
	void service.tick();
	return service;
}
