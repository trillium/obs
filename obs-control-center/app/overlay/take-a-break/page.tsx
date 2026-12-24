import { Socials } from "../../components/Socials";

export default function TakeABreak() {
	return (
		<div className="text-center">
			{/* Label */}
			<div className="animate-fade-up delay-100 mb-4 font-mono text-sm font-medium uppercase tracking-[0.4em] text-amber-brand/70">
				stepping away
			</div>

			{/* Title */}
			<h1 className="animate-fade-up delay-200 mb-6 text-[5.5rem] font-bold leading-none tracking-tight">
				Taking a Break
			</h1>

			{/* Accent line */}
			<div className="mx-auto mb-8 h-px w-64 origin-center bg-amber-brand/40 animate-line-expand delay-300" />

			{/* Slow breathing dot — distinct from BRB's three-dot pulse */}
			<div className="animate-fade-up delay-400 flex items-center justify-center">
				<span
					className="inline-block h-4 w-4 rounded-full bg-amber-brand"
					style={{
						animation: "dot-pulse 3.2s ease-in-out infinite",
					}}
				/>
			</div>

			{/* Subtext */}
			<p className="animate-fade-up delay-500 mt-8 font-mono text-lg font-light uppercase tracking-[0.3em] text-white/25">
				back in a bit — stretch, hydrate, breathe
			</p>

			<Socials />
		</div>
	);
}
