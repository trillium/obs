import {
	type Activity,
	type AgentsReading,
	mapAgents,
	offlineReading,
	type Snapshot,
} from "./agents.ts";

export const BRIDGE_URL =
	process.env.HERDR_BRIDGE_URL ?? "http://127.0.0.1:8787";

async function getJson<T>(base: string, path: string): Promise<T> {
	const response = await fetch(base + path, {
		signal: AbortSignal.timeout(2500),
	});
	if (!response.ok) throw new Error(`bridge answered ${response.status}`);
	return (await response.json()) as T;
}

/** Reads the herdr web bridge; any failure of the snapshot reads as the bridge being offline. */
export async function readAgents(
	repos: () => Promise<ReadonlySet<string> | null>,
	base = BRIDGE_URL,
): Promise<AgentsReading> {
	try {
		const [snapshot, activity] = await Promise.all([
			getJson<Snapshot>(base, "/api/snapshot"),
			getJson<Activity>(base, "/api/agent-activity").catch(
				(): Activity => ({}),
			),
		]);
		return {
			bridge: "online",
			agents: mapAgents(snapshot, activity, await repos()),
		};
	} catch {
		return offlineReading();
	}
}
