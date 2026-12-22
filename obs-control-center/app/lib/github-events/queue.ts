import type { Toast } from "./types.ts";

export const TOAST_MS = 6000;

export interface Scheduler {
	setTimeout(fn: () => void, ms: number): unknown;
	clearTimeout(handle: unknown): void;
}

/** Shows queued toasts one at a time, each for TOAST_MS. */
export class ToastQueue {
	private waiting: Toast[] = [];
	private timer: unknown = null;
	private seen = new Set<string>();

	private onShow: (toast: Toast | null) => void;
	private scheduler: Scheduler;

	constructor(
		onShow: (toast: Toast | null) => void,
		scheduler: Scheduler = globalThis,
	) {
		this.onShow = onShow;
		this.scheduler = scheduler;
	}

	/** Ignores a toast whose id was already queued, so overlapping polls cannot repeat it. */
	push(toast: Toast): void {
		if (this.seen.has(toast.id)) return;
		this.seen.add(toast.id);
		this.waiting.push(toast);
		if (this.timer === null) this.next();
	}

	dispose(): void {
		if (this.timer !== null) this.scheduler.clearTimeout(this.timer);
		this.timer = null;
		this.waiting = [];
	}

	private next(): void {
		const toast = this.waiting.shift();
		if (!toast) {
			this.timer = null;
			this.onShow(null);
			return;
		}
		this.onShow(toast);
		this.timer = this.scheduler.setTimeout(() => this.next(), TOAST_MS);
	}
}
