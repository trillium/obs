import type { GithubEvent, RepoInfo, Toast } from "./types.ts";

/**
 * Turns one public-events entry into a toast, or null when it must not appear.
 * Anything that names a private repository, or whose visibility could not be
 * confirmed (repo === null), is dropped: a leak on stream is worse than a
 * missed toast.
 */
export function toToast(
	event: GithubEvent,
	repo: RepoInfo | null,
): Toast | null {
	if (event.public === false) return null;
	if (!repo || repo.private) return null;

	const name = event.repo.name;
	const base = { id: event.id, repo: name };
	const home = `https://github.com/${name}`;
	const p = event.payload;

	switch (event.type) {
		case "PushEvent": {
			if (p.ref !== `refs/heads/${repo.defaultBranch}`) return null;
			const n: number = p.size ?? p.commits?.length ?? 1;
			return {
				...base,
				kind: "push",
				title: `Pushed ${n} commit${n === 1 ? "" : "s"} to ${repo.defaultBranch}`,
				url: `${home}/commits/${repo.defaultBranch}`,
			};
		}
		case "PullRequestEvent": {
			if (p.action !== "closed" || !p.pull_request?.merged) return null;
			return {
				...base,
				kind: "merge",
				title: `Merged #${p.pull_request.number}: ${p.pull_request.title}`,
				url: p.pull_request.html_url ?? `${home}/pull/${p.number}`,
			};
		}
		case "ReleaseEvent": {
			if (p.action !== "published") return null;
			const r = p.release;
			if (!r) return null;
			return {
				...base,
				kind: "release",
				title: `Released ${r.name || r.tag_name}`,
				url: r.html_url ?? `${home}/releases`,
			};
		}
		case "IssuesEvent": {
			if (p.action !== "opened" || !p.issue) return null;
			return {
				...base,
				kind: "issue",
				title: `New issue #${p.issue.number}: ${p.issue.title}`,
				url: p.issue.html_url ?? `${home}/issues/${p.issue.number}`,
			};
		}
		case "WatchEvent":
			if (p.action !== "started") return null;
			return { ...base, kind: "star", title: "Starred", url: home };
		case "ForkEvent":
			return { ...base, kind: "fork", title: "Forked", url: home };
		default:
			return null;
	}
}
