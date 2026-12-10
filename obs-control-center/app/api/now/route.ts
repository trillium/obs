import {
	isLoopbackRequest,
	parseNowText,
	readNow,
	writeNow,
} from "../../lib/now.ts";

export const dynamic = "force-dynamic";

export async function GET() {
	return Response.json(await readNow());
}

export async function POST(request: Request) {
	if (!isLoopbackRequest(request)) {
		return Response.json(
			{ error: "Only this machine may set it" },
			{ status: 403 },
		);
	}
	let body: unknown;
	try {
		body = await request.json();
	} catch {
		return Response.json({ error: "Body must be JSON" }, { status: 400 });
	}
	const parsed = parseNowText((body as { text?: unknown } | null)?.text);
	if (!parsed.ok) {
		return Response.json({ error: parsed.error }, { status: 400 });
	}
	return Response.json(await writeNow(parsed.text));
}
