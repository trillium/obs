"use client";

import { useEffect, useState } from "react";
import { useCowork } from "../hooks/useCowork";
import { useIsObs } from "../hooks/useObs";
import { formatClock, MAX_TASKS } from "../lib/cowork";

function Timer({
	timer,
	skew,
}: {
	timer: Exclude<
		NonNullable<ReturnType<typeof useCowork>["data"]>["timer"],
		{ status: "idle" }
	>;
	skew: number;
}) {
	const [now, setNow] = useState(() => Date.now() + skew);
	useEffect(() => {
		const id = setInterval(() => setNow(Date.now() + skew), 250);
		return () => clearInterval(id);
	}, [skew]);

	const left =
		timer.status === "running" ? timer.endsAt - now : timer.remainingMs;
	const isWork = timer.phase === "work";
	return (
		<div
			className={`rounded-lg border px-4 py-3 text-center ${
				isWork
					? "border-amber-brand/40 bg-black/60"
					: "border-emerald-400/40 bg-black/60"
			}`}
		>
			<div className="font-mono text-[11px] uppercase tracking-[0.3em] text-white/50">
				{isWork ? "focus" : "break"}
				{timer.status === "paused" ? " · paused" : ""}
			</div>
			<div className="font-display text-5xl font-bold tabular-nums">
				{formatClock(left)}
			</div>
		</div>
	);
}

/** The timer appears only while a sprint runs; the task list shows whenever it has rows. */
export function CoworkPanel() {
	const { data, skew } = useCowork();
	const isObs = useIsObs();
	if (!data) return null;
	const { timer, tasks } = data;
	return (
		<div
			className={`flex w-[360px] flex-col gap-3 font-display ${isObs ? "" : "pt-12"}`}
		>
			{isObs && <style>{"body{background:transparent!important}"}</style>}
			{timer.status !== "idle" && <Timer timer={timer} skew={skew} />}
			{tasks.length > 0 && (
				<ul className="rounded-lg border border-white/10 bg-black/60 px-4 py-3">
					{tasks.slice(0, MAX_TASKS).map((t) => (
						<li key={t.user} className="truncate text-lg leading-7">
							<span className="font-bold" style={{ color: t.color }}>
								{t.name}
							</span>
							<span className="text-white/80">: {t.text}</span>
						</li>
					))}
				</ul>
			)}
		</div>
	);
}
