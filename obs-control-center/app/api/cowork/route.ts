import { type ApiRequest, apply, tick } from "../../lib/cowork.ts";
import { loadState, saveState } from "../../lib/coworkStore.ts";

export const dynamic = "force-dynamic";

function snapshot(now: number) {
	const state = loadState();
	return { ...state, timer: tick(state.timer, now), now };
}

export async function GET() {
	return Response.json(snapshot(Date.now()));
}

// Firebot sends viewer text in the query string (URL-encoded with
// $encodeForUrl), because a quote in a chat message would break a JSON body.
// A JSON body works too and wins where both name a field.
export async function POST(request: Request) {
	const params = new URL(request.url).searchParams;
	let body: Partial<ApiRequest> = {};
	if (request.headers.get("content-type")?.includes("json")) {
		try {
			body = await request.json();
		} catch {
			return Response.json(
				{ error: "Body is not valid JSON" },
				{ status: 400 },
			);
		}
	}
	const field = (key: keyof ApiRequest) => {
		const fromBody = body[key];
		return typeof fromBody === "string"
			? fromBody
			: (params.get(key) ?? undefined);
	};
	const req: ApiRequest = {
		action: field("action") ?? "",
		user: field("user"),
		name: field("name"),
		color: field("color"),
		text: field("text"),
	};

	const now = Date.now();
	const outcome = apply(loadState(), req, now);
	if (!outcome) {
		return Response.json(
			{ error: `Unknown action or missing user: ${req.action}` },
			{ status: 400 },
		);
	}
	saveState(outcome.state);

	if (params.get("format") === "text") {
		return new Response(outcome.reply, {
			headers: { "Content-Type": "text/plain; charset=utf-8" },
		});
	}
	return Response.json({
		reply: outcome.reply,
		...outcome.state,
		timer: tick(outcome.state.timer, now),
		now,
	});
}
