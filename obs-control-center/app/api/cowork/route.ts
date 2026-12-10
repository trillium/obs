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
export async function POST(request: Request) {
	// A web page can send a body-less cross-origin POST without a preflight;
	// Firebot and curl send no Origin header, a browser always does.
	const origin = request.headers.get("origin");
	const host = request.headers.get("host") ?? new URL(request.url).host;
	if (origin && (!URL.canParse(origin) || new URL(origin).host !== host)) {
		return Response.json(
			{ error: "Cross-origin request refused" },
			{ status: 403 },
		);
	}
	const params = new URL(request.url).searchParams;
	const req: ApiRequest = {
		action: params.get("action") ?? "",
		user: params.get("user") ?? undefined,
		name: params.get("name") ?? undefined,
		color: params.get("color") ?? undefined,
		text: params.get("text") ?? undefined,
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
