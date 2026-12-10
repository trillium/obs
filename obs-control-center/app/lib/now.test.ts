// Intent: the OBS-22 agent-overlay plan, part 7 -- GET and POST /api/now keep
// one line of at most 80 characters in a state file, and POST answers only
// loopback.
import assert from "node:assert/strict";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import {
	isLoopbackRequest,
	NOW_MAX_LENGTH,
	parseNowText,
	readNow,
	writeNow,
} from "./now.ts";

test("text of exactly 80 characters is kept and 81 is refused", () => {
	assert.equal(parseNowText("x".repeat(NOW_MAX_LENGTH)).ok, true);
	assert.deepEqual(parseNowText("x".repeat(NOW_MAX_LENGTH + 1)), {
		ok: false,
		error: "text is over 80 characters",
	});
});

test("line breaks collapse so the text stays one line", () => {
	assert.deepEqual(parseNowText("  fixing\n\nthe   overlay \r\n"), {
		ok: true,
		text: "fixing the overlay",
	});
});

test("a non-string is refused", () => {
	assert.equal(parseNowText(42).ok, false);
});

test("what was written reads back, and an absent file reads as empty", async () => {
	const dir = await mkdtemp(join(tmpdir(), "now-"));
	try {
		const file = join(dir, "nested", "now.json");
		assert.deepEqual(await readNow(file), { text: "", updatedAt: null });
		const saved = await writeNow("building the overlay", file);
		assert.equal((await readNow(file)).text, "building the overlay");
		assert.equal(
			JSON.parse(await readFile(file, "utf8")).updatedAt,
			saved.updatedAt,
		);
	} finally {
		await rm(dir, { recursive: true });
	}
});

const post = (url: string, headers: Record<string, string> = {}) =>
	new Request(url, { method: "POST", headers });

test("loopback hosts may write", () => {
	for (const host of ["127.0.0.1:7400", "localhost:7400", "[::1]:7400"]) {
		assert.equal(
			isLoopbackRequest(post(`http://${host}/api/now`, { host })),
			true,
			host,
		);
	}
});

test("a LAN or tailnet host, a proxy header or a foreign page's origin may not", () => {
	assert.equal(
		isLoopbackRequest(
			post("http://192.168.1.20:7400/api/now", { host: "192.168.1.20:7400" }),
		),
		false,
	);
	assert.equal(
		isLoopbackRequest(
			post("http://127.0.0.1:7400/api/now", {
				host: "127.0.0.1:7400",
				"x-forwarded-for": "10.0.0.9",
			}),
		),
		false,
	);
	assert.equal(
		isLoopbackRequest(
			post("http://127.0.0.1:7400/api/now", {
				host: "127.0.0.1:7400",
				origin: "https://example.com",
			}),
		),
		false,
	);
});
