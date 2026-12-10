import { getService } from "../../lib/github-events/service";

export const dynamic = "force-dynamic";

/** Reads what the service's own 15 s interval has polled. Toasts newer than `after` (a GitHub event id), oldest first. */
export async function GET(request: Request) {
	const service = getService();
	if (!service) return Response.json({ toasts: [], configured: false });
	const after = new URL(request.url).searchParams.get("after");
	const index = after ? service.toasts.findIndex((t) => t.id === after) : -1;
	return Response.json({
		configured: true,
		toasts: index >= 0 ? service.toasts.slice(index + 1) : service.toasts,
	});
}
