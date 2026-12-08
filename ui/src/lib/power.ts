/** Power drawn by the servers blt checks (docs/infrastructure.md): as
 * the Infrastructure → Power page and each server's page show it. */
import type { components } from '$lib/api/schema';

export type PowerOut = components['schemas']['PowerOut'];
export type ServerPower = components['schemas']['ServerPowerOut'];
export type RackPower = components['schemas']['RackPowerOut'];

/** The windows the power page offers. */
export const WINDOWS = [
	{ hours: 24, label: '24 hours' },
	{ hours: 168, label: '7 days' },
	{ hours: 720, label: '30 days' }
] as const;

/** The window asked for in ?hours=, or the first. */
export function windowHours(value: string | null): number {
	const hours = Number(value);
	return WINDOWS.some((w) => w.hours === hours) ? hours : WINDOWS[0].hours;
}

/** Watts as people say them: 533 W, 12.4 kW. */
export function watts(value: number | null | undefined): string {
	if (value === null || value === undefined) return '—';
	if (Math.abs(value) < 1000) return `${Math.round(value)} W`;
	const kw = value / 1000;
	return `${kw < 100 ? kw.toFixed(1) : Math.round(kw)} kW`;
}

/** Energy: 980 Wh, 12.3 kWh, 1.4 MWh. */
export function energy(kwh: number | null | undefined): string {
	if (kwh === null || kwh === undefined) return '—';
	if (kwh < 1) return `${Math.round(kwh * 1000)} Wh`;
	if (kwh < 1000) return `${kwh < 100 ? kwh.toFixed(1) : Math.round(kwh)} kWh`;
	return `${(kwh / 1000).toFixed(1)} MWh`;
}

/** What share of its capacity it draws, as a whole percent, or null. */
export function share(value: number | null | undefined, capacity: number | null | undefined): number | null {
	if (value === null || value === undefined || !capacity) return null;
	return Math.round((value / capacity) * 100);
}

/** A rack's heading: "R12 · row 3 · DC1 Hall 2", or "Not located". */
export function rackLabel(rack: Pick<RackPower, 'rack' | 'row' | 'room'>): string {
	if (!rack.rack) return 'Not located';
	return [rack.rack, rack.row ? `row ${rack.row}` : null, rack.room].filter(Boolean).join(' · ');
}

/** A server's history of draws (newest-first checks, as the API gives
 * them) as chart points, oldest first; checks that did not read it are
 * left out. */
export function drawHistory(checks: { checked_at: string; power_watts?: number | null }[]): { at: string; watts: number }[] {
	return checks
		.filter((c) => c.power_watts !== null && c.power_watts !== undefined)
		.map((c) => ({ at: c.checked_at, watts: c.power_watts as number }))
		.reverse();
}

// --- in the report (redfish_sdk.HealthReport) ---

export interface SupplyPower {
	name: string;
	input_watts: number | null;
	output_watts: number | null;
	capacity_watts: number | null;
}

export interface Power {
	consumed_watts: number | null;
	average_watts: number | null;
	min_watts: number | null;
	max_watts: number | null;
	interval_minutes: number | null;
	capacity_watts: number | null;
	supplies: SupplyPower[];
}
