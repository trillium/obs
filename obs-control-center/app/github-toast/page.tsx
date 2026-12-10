"use client";

import { useEffect, useState } from "react";
import { ToastQueue } from "../lib/github-events/queue";
import type { Toast } from "../lib/github-events/types";

const LABEL: Record<Toast["kind"], string> = {
	push: "push",
	merge: "merged",
	release: "release",
	issue: "issue",
	star: "star",
	fork: "fork",
};

export default function GithubToast() {
	const [toast, setToast] = useState<Toast | null>(null);

	useEffect(() => {
		const queue = new ToastQueue(setToast);
		let after: string | null = null;
		// Start from now: the first answer is only used to find the newest id.
		let first = true;
		const load = async () => {
			try {
				const url = after
					? `/api/github-events?after=${encodeURIComponent(after)}`
					: "/api/github-events";
				const { toasts } = (await (await fetch(url)).json()) as {
					toasts: Toast[];
				};
				if (toasts.length) after = toasts[toasts.length - 1].id;
				if (!first) for (const t of toasts) queue.push(t);
				first = false;
			} catch {}
		};
		void load();
		const timer = setInterval(load, 10_000);
		return () => {
			clearInterval(timer);
			queue.dispose();
		};
	}, []);

	return (
		<>
			{/* The root layout paints the body opaque; a browser source needs it clear to sit over the stream. */}
			<style>{"body{background:transparent!important}"}</style>
			<div className="fixed bottom-4 left-0 w-[420px] px-4">
				{toast && (
					<div
						key={toast.id}
						className="animate-fade-up rounded-lg border border-amber-brand/40 bg-surface-raised/95 p-3 font-mono text-sm text-white"
					>
						<div className="text-xs uppercase tracking-widest text-amber-brand">
							{LABEL[toast.kind]} · {toast.repo}
						</div>
						<div className="mt-1 truncate">{toast.title}</div>
					</div>
				)}
			</div>
		</>
	);
}
