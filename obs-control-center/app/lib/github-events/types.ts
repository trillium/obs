export type ToastKind =
	| "push"
	| "merge"
	| "release"
	| "issue"
	| "star"
	| "fork";

export interface Toast {
	/** GitHub's event id, unique and increasing. */
	id: string;
	kind: ToastKind;
	repo: string;
	title: string;
	url: string;
}

export interface GithubEvent {
	id: string;
	type: string;
	public?: boolean;
	repo: { name: string };
	payload: EventPayload;
}

/** What the poller knows about a repository, from GET /repos/{owner}/{name}. */
export interface RepoInfo {
	private: boolean;
	defaultBranch: string;
}

/** The fields of GitHub's event payloads this service reads. */
export interface EventPayload {
	action?: string;
	ref?: string;
	size?: number;
	number?: number;
	commits?: unknown[];
	pull_request?: {
		merged?: boolean;
		number: number;
		title: string;
		html_url?: string;
	};
	release?: { name?: string; tag_name: string; html_url?: string };
	issue?: { number: number; title: string; html_url?: string };
}
