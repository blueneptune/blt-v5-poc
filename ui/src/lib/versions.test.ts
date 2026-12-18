import { describe, expect, it } from 'vitest';
import { compare, packageNames, summary, type Machine, type Versions } from './versions';

const machine = (role: 'worker' | 'collector', name: string, host: string, packages: Record<string, string>): Machine => ({
	key: `blt-versions-${name}-${host}`,
	role,
	name,
	host,
	platform: 'Linux 6.12',
	python: '3.12.8',
	packages,
	reported_at: '2026-12-18T09:30:00+00:00'
});

const versions = (machines: Machine[]): Versions => ({
	api: { blt: '2026.12.18', python: '3.12.8', packages: {}, postgres: '17.2', migration: 'e5b9c3d7a2f8' },
	prefect: { configured: true, version: '3.8.8', error: null },
	machines
});

const current = { blt: '2026.12.18', prefect: '3.8.8', 'netbackup-sdk': '0.2.2' };

describe('packageNames', () => {
	it('puts blt and Prefect first, then the SDKs, then anything else by name', () => {
		expect(packageNames({ zeta: '1', 'rubrik-sdk': '0.3.0', blt: 'x', alpha: '2', prefect: '3' })).toEqual([
			'blt',
			'prefect',
			'rubrik-sdk',
			'alpha',
			'zeta'
		]);
	});
});

describe('compare and summary', () => {
	it('says everything matches when it does', () => {
		const v = versions([machine('worker', 'blt', 'w', current), machine('collector', 'us', 'tools01', current)]);
		const lines = compare(v);
		expect(lines.map((l) => [l.behind, l.differs])).toEqual([
			[false, []],
			[false, []]
		]);
		expect(summary(v, lines)).toBe('Everything runs 2026.12.18, on all 2 machines.');
	});

	it('names a collector left on an older release, and other package versions', () => {
		const v = versions([
			machine('worker', 'blt', 'w', current),
			machine('collector', 'uk', 'win01', { ...current, blt: '2026.12.08', 'netbackup-sdk': '0.2.1' }),
			machine('collector', 'us', 'tools01', { ...current, prefect: '3.8.7' })
		]);
		const lines = compare(v);
		expect(lines[1]).toMatchObject({ behind: true, differs: ['blt', 'netbackup-sdk'] });
		expect(lines[2]).toMatchObject({ behind: false, differs: ['prefect'] });
		expect(summary(v, lines)).toBe(
			"blt's API runs 2026.12.18; Collector uk on win01 runs 2026.12.08; Collector us on tools01 has other versions of prefect."
		);
	});

	it('compares blt to the API even with no worker report, and nothing else', () => {
		const v = versions([machine('collector', 'uk', 'win01', { blt: '2026.12.08', prefect: '3.0.0' })]);
		expect(compare(v)[0]).toMatchObject({ behind: true, differs: ['blt'] });
	});

	it('says when nothing has reported yet', () => {
		const v = versions([]);
		expect(summary(v, compare(v))).toBe("blt's API runs 2026.12.18. No worker or collector has reported what it runs yet.");
	});
});
