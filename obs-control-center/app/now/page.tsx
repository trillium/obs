"use client";

import { useEffect, useState } from "react";

type State = "working" | "waiting" | "idle";
interface AgentLine {
	agent: string;
	state: State;
	project: string | null;
}
interface Agents {
	bridge: "online" | "offline";
	agents: AgentLine[];
}

const AGENTS = ["claude", "pi", "agy"];
const OFFLINE: Agents = {
	bridge: "offline",
	agents: AGENTS.map((agent) => ({ agent, state: "idle", project: null })),
};

const DOT: Record<State, string> = {
	working: "bg-emerald-400 animate-pulse",
	waiting: "bg-amber-brand",
	idle: "bg-white/25",
};

async function getJson<T>(url: string): Promise<T | null> {
	try {
		const res = await fetch(url, { cache: "no-store" });
		return res.ok ? ((await res.json()) as T) : null;
	} catch {
		return null;
	}
}

// Sized for the slot under the code in Screen + Side: about 440x146 at 1080p.
export default function NowPage() {
	const [now, setNow] = useState("");
	const [agents, setAgents] = useState<Agents>(OFFLINE);

	useEffect(() => {
		let cancelled = false;
		const load = async () => {
			const [line, reading] = await Promise.all([
				getJson<{ text: string }>("/api/now"),
				getJson<Agents>("/api/agents"),
			]);
			if (cancelled) return;
			if (line) setNow(line.text);
			setAgents(reading ?? OFFLINE);
		};
		load();
		const id = setInterval(load, 3000);
		return () => {
			cancelled = true;
			clearInterval(id);
		};
	}, []);

	const offline = agents.bridge === "offline";

	return (
		<div className="flex h-screen w-screen items-center justify-center overflow-hidden bg-transparent font-display">
			<div className="flex h-[146px] w-[440px] flex-col justify-between rounded-lg border border-amber-brand/25 bg-black/55 px-3.5 py-2.5 backdrop-blur-sm">
				<div>
					<div className="text-[9px] uppercase tracking-[0.28em] text-amber-brand/70">
						Now working on
					</div>
					<div className="mt-1 truncate text-[16px] leading-tight text-white/90">
						{now || "…"}
					</div>
				</div>
				<div className="space-y-1">
					{agents.agents.map(({ agent, state, project }) => (
						<div
							key={agent}
							className="flex items-center gap-2 font-mono text-[12px] leading-none"
						>
							<span
								className={`h-2 w-2 shrink-0 rounded-full ${offline ? "bg-white/15" : DOT[state]}`}
							/>
							<span className="w-12 shrink-0 text-white/80">{agent}</span>
							<span className="w-16 shrink-0 text-white/50">
								{offline ? "offline" : state}
							</span>
							<span className="truncate text-amber-brand/80">
								{offline ? "" : (project ?? "")}
							</span>
						</div>
					))}
				</div>
			</div>
		</div>
	);
}
