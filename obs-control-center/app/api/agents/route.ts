import { readAgents } from "../../lib/bridge.ts";
import { publicRepoNames } from "../../lib/publicRepos.ts";

export const dynamic = "force-dynamic";

/** The browser gets only agent, state and a public repo name; the bridge's raw readings stay on the server. */
export async function GET() {
	return Response.json(await readAgents(() => publicRepoNames()));
}
