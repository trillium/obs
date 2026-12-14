/**
 * Turns the herdr web bridge's readings into what the Now overlay may show.
 *
 * The bridge's snapshot carries pane titles, working directories and
 * workspace names, none of which may go on air. This module takes only an
 * agent's name, its status and, when the project's GitHub repo is public, the
 * repo's name. Nothing else leaves it.
 */

export const AGENT_NAMES = ["claude", "pi", "agy"] as const;
export type AgentName = (typeof AGENT_NAMES)[number];
export type AgentState = "working" | "waiting" | "idle";

export interface AgentLine {
	agent: AgentName;
	state: AgentState;
	project: string | null;
}

export interface AgentsReading {
	bridge: "online" | "offline";
	agents: AgentLine[];
}

interface Pane {
	pane_id?: string;
	workspace_id?: string;
	agent?: string | null;
	agent_status?: string;
	cwd?: string;
	foreground_cwd?: string;
}
interface Workspace {
	workspace_id?: string;
	label?: string;
}
export interface Snapshot {
	panes?: Pane[];
	workspaces?: Workspace[];
}
export interface Activity {
	records?: { pane_id?: string; agent_status?: string }[];
}

/** herdr: working = running a turn; blocked and done = it needs the captain; the rest is idle. */
export function mapStatus(status: string | undefined): AgentState {
	if (status === "working") return "working";
	if (status === "blocked" || status === "done") return "waiting";
	return "idle";
}

const RANK: Record<AgentState, number> = { working: 2, waiting: 1, idle: 0 };

function lastSegment(path: string | undefined): string | null {
	if (!path) return null;
	const parts = path.split("/").filter(Boolean);
	return parts.length ? parts[parts.length - 1] : null;
}

export function offlineReading(): AgentsReading {
	return {
		bridge: "offline",
		agents: AGENT_NAMES.map((agent) => ({
			agent,
			state: "idle",
			project: null,
		})),
	};
}

/**
 * Per agent: the busiest pane's state. The project is a candidate name from
 * that pane (folder name, then workspace label), shown only when it is one of
 * `publicRepos`; pass null for no names at all.
 */
export function mapAgents(
	snapshot: Snapshot,
	activity: Activity,
	publicRepos: ReadonlySet<string> | null,
): AgentLine[] {
	const fresh = new Map<string, string>();
	for (const record of activity.records ?? []) {
		if (record.pane_id && record.agent_status) {
			fresh.set(record.pane_id, record.agent_status);
		}
	}
	const labels = new Map<string, string>();
	for (const workspace of snapshot.workspaces ?? []) {
		if (workspace.workspace_id && workspace.label) {
			labels.set(workspace.workspace_id, workspace.label);
		}
	}
	const publicByLowerName = new Map<string, string>();
	for (const repo of publicRepos ?? [])
		publicByLowerName.set(repo.toLowerCase(), repo);

	return AGENT_NAMES.map((agent) => {
		let best: AgentLine = { agent, state: "idle", project: null };
		let bestRank = -1;
		for (const pane of snapshot.panes ?? []) {
			if (pane.agent !== agent) continue;
			const status =
				(pane.pane_id && fresh.get(pane.pane_id)) || pane.agent_status;
			const state = mapStatus(status);
			let project: string | null = null;
			const candidates = [
				lastSegment(pane.foreground_cwd),
				lastSegment(pane.cwd),
				pane.workspace_id ? labels.get(pane.workspace_id) : undefined,
			];
			for (const candidate of candidates) {
				const match =
					candidate && publicByLowerName.get(candidate.toLowerCase());
				if (match) {
					project = match;
					break;
				}
			}
			if (
				RANK[state] > bestRank ||
				(RANK[state] === bestRank && !best.project && project)
			) {
				best = { agent, state, project };
				bestRank = RANK[state];
			}
		}
		return best;
	});
}
