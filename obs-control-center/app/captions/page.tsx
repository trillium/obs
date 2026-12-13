"use client";

import { useEffect, useState } from "react";
import { useCaptions } from "../hooks/useCaptions";
import { useIsObs } from "../hooks/useObs";
import { FADE_AFTER_MS } from "../lib/captions";

// OBS browser source for the 1440x270 slot under the code in
// [1080p] Screen + Side (the screen box is 1440x810 at the top left).
// Query: ?source=<LocalVocal text source>. The server reads the text from OBS
// over obs-websocket with OBS's own saved password. Nothing here is persisted.
export default function Captions() {
	const isObs = useIsObs();
	const [source, setSource] = useState<string | null>(null);
	useEffect(() => {
		setSource(
			new URLSearchParams(window.location.search).get("source") ??
				"LocalVocal Captions",
		);
	}, []);
	const lines = useCaptions(source);

	return (
		<div
			className={`flex h-[270px] flex-col justify-end overflow-hidden px-10 pb-6 text-center ${
				isObs ? "w-[1440px]" : "w-full max-w-[1440px] bg-black/40"
			}`}
		>
			{isObs && <style>{"body{background:transparent!important}"}</style>}
			{/* Two lines of text high, so a long sentence can never show a third. */}
			<div className="flex max-h-[88px] flex-col justify-end overflow-hidden">
				{lines.map((line) => (
					<p
						key={line.at}
						className="font-display text-[34px] font-semibold leading-[44px] text-white [text-shadow:0_2px_6px_rgba(0,0,0,0.9)]"
						style={{
							animation: `caption-fade 400ms ease-out ${FADE_AFTER_MS - 400}ms forwards`,
						}}
					>
						{line.text}
					</p>
				))}
			</div>
		</div>
	);
}
