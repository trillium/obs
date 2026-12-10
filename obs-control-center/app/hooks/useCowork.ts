"use client";

import { useEffect, useState } from "react";
import type { CoworkState } from "../lib/cowork";

export type CoworkSnapshot = CoworkState & { now: number };

/** Polls /api/cowork; `skew` is server time minus browser time, so countdowns follow the server's clock. */
export function useCowork(pollMs = 2000) {
	const [data, setData] = useState<CoworkSnapshot | null>(null);
	const [skew, setSkew] = useState(0);

	useEffect(() => {
		let alive = true;
		const load = () =>
			fetch("/api/cowork", { cache: "no-store" })
				.then((r) => r.json())
				.then((d: CoworkSnapshot) => {
					if (!alive) return;
					setData(d);
					setSkew(d.now - Date.now());
				})
				.catch(() => {});
		load();
		const id = setInterval(load, pollMs);
		return () => {
			alive = false;
			clearInterval(id);
		};
	}, [pollMs]);

	return { data, skew };
}
