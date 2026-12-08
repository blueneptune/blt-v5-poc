import { describe, expect, it } from 'vitest';
import { drawHistory, energy, rackLabel, share, watts, windowHours } from './power';

describe('power', () => {
	it('says watts as people do', () => {
		expect(watts(532.6)).toBe('533 W');
		expect(watts(12_400)).toBe('12.4 kW');
		expect(watts(240_000)).toBe('240 kW');
		expect(watts(null)).toBe('—');
	});

	it('says energy as people do', () => {
		expect(energy(0.98)).toBe('980 Wh');
		expect(energy(12.34)).toBe('12.3 kWh');
		expect(energy(1400)).toBe('1.4 MWh');
		expect(energy(undefined)).toBe('—');
	});

	it('takes only the windows it offers', () => {
		expect(windowHours('168')).toBe(168);
		expect(windowHours('5')).toBe(24);
		expect(windowHours(null)).toBe(24);
	});

	it('gives a share of capacity only when there is one', () => {
		expect(share(550, 1100)).toBe(50);
		expect(share(550, null)).toBeNull();
		expect(share(null, 1100)).toBeNull();
	});

	it('names racks, and those not located', () => {
		expect(rackLabel({ rack: 'R12', row: '3', room: 'DC1 Hall 2' })).toBe('R12 · row 3 · DC1 Hall 2');
		expect(rackLabel({ rack: null, row: null, room: null })).toBe('Not located');
	});

	it('charts a server’s draws oldest first, skipping checks that did not read it', () => {
		const checks = [
			{ checked_at: '2026-12-08T14:00:00Z', power_watts: 500 },
			{ checked_at: '2026-12-08T13:45:00Z', power_watts: null },
			{ checked_at: '2026-12-08T13:30:00Z', power_watts: 480 }
		];
		expect(drawHistory(checks)).toEqual([
			{ at: '2026-12-08T13:30:00Z', watts: 480 },
			{ at: '2026-12-08T14:00:00Z', watts: 500 }
		]);
	});
});
