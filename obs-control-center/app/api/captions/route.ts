import { followCaptionSource } from "../../lib/captionFeed";

export const dynamic = "force-dynamic";

/** Server-sent events: one `{text}` per change of LocalVocal's text source. */
export async function GET(request: Request) {
	const source =
		new URL(request.url).searchParams.get("source") ?? "LocalVocal Captions";
	const encoder = new TextEncoder();
	let stop = () => {};

	const readable = new ReadableStream({
		start(controller) {
			controller.enqueue(encoder.encode(": open\n\n"));
			stop = followCaptionSource(source, (text) => {
				controller.enqueue(
					encoder.encode(`data: ${JSON.stringify({ text })}\n\n`),
				);
			});
			request.signal.addEventListener("abort", () => stop());
		},
		cancel() {
			stop();
		},
	});

	return new Response(readable, {
		headers: {
			"Content-Type": "text/event-stream",
			"Cache-Control": "no-cache",
			Connection: "keep-alive",
		},
	});
}
