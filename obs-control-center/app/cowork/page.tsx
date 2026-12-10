import { CoworkPanel } from "./CoworkPanel";

// Add as an OBS browser source over the top of the chat column. The page has
// no background of its own, so only the timer and the task rows draw.
export default function Cowork() {
	return (
		<div className="p-4">
			<CoworkPanel />
		</div>
	);
}
