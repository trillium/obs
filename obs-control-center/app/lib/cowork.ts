/** Co-working state: a Pomodoro timer and a chat task list. Pure functions; the clock is always passed in. */

export const WORK_MS = 50 * 60 * 1000;
export const BREAK_MS = 10 * 60 * 1000;
export const MAX_TASKS = 10;
export const MAX_TASK_LENGTH = 80;

export type Phase = "work" | "break";

/** `idle` shows nothing; `running` and `paused` both count as a sprint in progress. */
export type TimerState =
	| { status: "idle"; sprints: number }
	| {
			status: "running";
			phase: Phase;
			endsAt: number;
			sprints: number;
	  }
	| {
			status: "paused";
			phase: Phase;
			remainingMs: number;
			sprints: number;
	  };

export interface Task {
	/** Lowercase login: one task per viewer. */
	user: string;
	name: string;
	color: string;
	text: string;
}

export interface CoworkState {
	timer: TimerState;
	tasks: Task[];
}

export function emptyState(): CoworkState {
	return { timer: { status: "idle", sprints: 0 }, tasks: [] };
}

export function phaseMs(phase: Phase): number {
	return phase === "work" ? WORK_MS : BREAK_MS;
}

/**
 * Moves a running timer through every phase boundary that passed by `now`.
 * The next phase starts where the last one ended, not at `now`, so a late
 * poll never stretches a sprint; a work phase that ends counts one sprint.
 */
export function tick(timer: TimerState, now: number): TimerState {
	if (timer.status !== "running") return timer;
	let { phase, endsAt, sprints } = timer;
	while (now >= endsAt) {
		if (phase === "work") sprints += 1;
		phase = phase === "work" ? "break" : "work";
		endsAt += phaseMs(phase);
	}
	return { status: "running", phase, endsAt, sprints };
}

export interface Outcome {
	state: CoworkState;
	reply: string;
}

export type TimerAction = "start" | "pause" | "stop";

export function formatClock(ms: number): string {
	const total = Math.max(0, Math.ceil(ms / 1000));
	const m = Math.floor(total / 60);
	const s = total % 60;
	return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

export function timerAction(
	state: CoworkState,
	action: TimerAction,
	now: number,
): Outcome {
	const timer = tick(state.timer, now);
	const withTimer = (t: TimerState): CoworkState => ({ ...state, timer: t });

	if (action === "start") {
		if (timer.status === "running") {
			return {
				state: withTimer(timer),
				reply: `The ${timer.phase} timer is already running: ${formatClock(timer.endsAt - now)} left.`,
			};
		}
		if (timer.status === "paused") {
			return {
				state: withTimer({
					status: "running",
					phase: timer.phase,
					endsAt: now + timer.remainingMs,
					sprints: timer.sprints,
				}),
				reply: `Timer resumed: ${formatClock(timer.remainingMs)} left of the ${timer.phase}.`,
			};
		}
		return {
			state: withTimer({
				status: "running",
				phase: "work",
				endsAt: now + WORK_MS,
				sprints: timer.sprints,
			}),
			reply: "Sprint started: 50 minutes of work, then a 10 minute break.",
		};
	}

	if (action === "pause") {
		if (timer.status !== "running") {
			return {
				state: withTimer(timer),
				reply:
					timer.status === "paused"
						? "The timer is already paused."
						: "No sprint is running.",
			};
		}
		return {
			state: withTimer({
				status: "paused",
				phase: timer.phase,
				remainingMs: timer.endsAt - now,
				sprints: timer.sprints,
			}),
			reply: `Timer paused with ${formatClock(timer.endsAt - now)} left.`,
		};
	}

	if (timer.status === "idle") {
		return { state: withTimer(timer), reply: "No sprint is running." };
	}
	return {
		state: withTimer({ status: "idle", sprints: timer.sprints }),
		reply: `Sprint stopped after ${timer.sprints} finished work ${timer.sprints === 1 ? "phase" : "phases"}.`,
	};
}

const HEX_COLOR = /^#[0-9a-f]{6}$/i;

/**
 * Twitch gives a viewer who never picked a color one of its own defaults,
 * which the chat message carries. Without one here, a fixed palette keyed on
 * the login keeps a name the same color all stream.
 */
const FALLBACK_COLORS = [
	"#ff4a4a",
	"#ff8a3d",
	"#e5c100",
	"#2ecc71",
	"#1abc9c",
	"#3aa0ff",
	"#8a6bff",
	"#ff5fa8",
];

export function colorFor(user: string, color: string | undefined): string {
	if (color && HEX_COLOR.test(color)) return color.toLowerCase();
	let hash = 0;
	for (const ch of user) hash = (hash * 31 + ch.charCodeAt(0)) >>> 0;
	return FALLBACK_COLORS[hash % FALLBACK_COLORS.length];
}

export interface Viewer {
	user: string;
	name?: string;
	color?: string;
}

export type TaskAction = "add" | "done" | "drop" | "mine" | "clear";

export function taskAction(
	state: CoworkState,
	action: TaskAction,
	viewer: Viewer,
	text = "",
): Outcome {
	const user = viewer.user.trim().toLowerCase();
	const name = viewer.name?.trim() || user;
	const index = state.tasks.findIndex((t) => t.user === user);
	const current = state.tasks[index];

	if (action === "clear") {
		return {
			state: { ...state, tasks: [] },
			reply: "The task list is cleared.",
		};
	}

	if (action === "mine") {
		return {
			state,
			reply: current
				? `${current.name}, your task: ${current.text}`
				: `${name}, you have no task. Add one with !task <text>.`,
		};
	}

	if (action === "done" || action === "drop") {
		if (!current) {
			return {
				state,
				reply: `${name}, you have no task to ${action === "done" ? "finish" : "drop"}.`,
			};
		}
		return {
			state: { ...state, tasks: state.tasks.filter((t) => t.user !== user) },
			reply:
				action === "done"
					? `${name} finished: ${current.text}`
					: `${name} dropped: ${current.text}`,
		};
	}

	const clean = text.replace(/\s+/g, " ").trim().slice(0, MAX_TASK_LENGTH);
	if (!clean) {
		return {
			state,
			reply: `${name}, say what you are working on: !task <text>.`,
		};
	}
	const task: Task = {
		user,
		name,
		color: colorFor(user, viewer.color),
		text: clean,
	};
	if (current) {
		const tasks = [...state.tasks];
		tasks[index] = task;
		return {
			state: { ...state, tasks },
			reply: `${name}, task updated: ${clean}`,
		};
	}
	if (state.tasks.length >= MAX_TASKS) {
		return {
			state,
			reply: `${name}, the list is full (${MAX_TASKS} tasks). Try again when someone finishes.`,
		};
	}
	return {
		state: { ...state, tasks: [...state.tasks, task] },
		reply: `${name}, task added: ${clean}`,
	};
}

/** Stream start: an empty list and no sprint carried over from the last stream. */
export function resetForStream(): Outcome {
	return { state: emptyState(), reply: "Co-working reset for the new stream." };
}

export const API_ACTIONS = [
	"start",
	"pause",
	"stop",
	"task",
	"done",
	"drop",
	"mytask",
	"clear",
	"reset",
] as const;
export type ApiAction = (typeof API_ACTIONS)[number];

export interface ApiRequest {
	action: string;
	user?: string;
	name?: string;
	color?: string;
	text?: string;
}

/** One entry point for /api/cowork. Returns null for an unknown action or a viewer command with no user. */
export function apply(
	state: CoworkState,
	req: ApiRequest,
	now: number,
): Outcome | null {
	switch (req.action) {
		case "start":
		case "pause":
		case "stop":
			return timerAction(state, req.action, now);
		case "reset":
			return resetForStream();
		case "clear":
			return taskAction(state, "clear", { user: "" });
		case "task":
		case "done":
		case "drop":
		case "mytask": {
			if (!req.user?.trim()) return null;
			const viewer = { user: req.user, name: req.name, color: req.color };
			const kind =
				req.action === "task"
					? "add"
					: req.action === "mytask"
						? "mine"
						: req.action;
			return taskAction(state, kind, viewer, req.text);
		}
		default:
			return null;
	}
}
