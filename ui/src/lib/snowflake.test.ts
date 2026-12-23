import { describe, expect, it } from 'vitest';
import { landing, mirrorDeployment, readHow, rows, splitLines, type Deployment, type MirrorRun } from './snowflake';

const deployment = (flow_name: string, name: string, scheduled: boolean): Deployment => ({
	id: `${flow_name}-${name}`,
	name,
	flow_name,
	paused: false,
	schedules: scheduled ? [{ cron: '30 6 * * *', timezone: 'UTC', active: true, interval_seconds: null }] : [],
	parameters: {},
	parameter_schema: {}
});

describe('mirrorDeployment', () => {
	it('picks the scheduled mirror deployment', () => {
		const found = mirrorDeployment([
			deployment('blt-commvault-collect-jobs', 'hourly', true),
			deployment('blt-snowflake-mirror', 'by-hand', false),
			deployment('blt-snowflake-mirror', 'daily', true)
		]);
		expect(found?.name).toBe('daily');
	});
	it('is null without one', () => {
		expect(mirrorDeployment([deployment('blt-commvault-collect-jobs', 'hourly', true)])).toBeNull();
	});
});

describe('lines', () => {
	const run = {
		tables: [
			{ table: 'NETBACKUP_JOB', rows: 1520, since: '2026-12-16T05:30:00Z' },
			{ table: 'NETBACKUP_SLP', rows: 12, since: null },
			{ table: 'RUBRIK_JOB', rows: 0, since: '2026-12-16T05:30:00Z' }
		]
	} as MirrorRun;

	it('says how each table was read', () => {
		expect(readHow(run.tables[1])).toBe('whole');
		expect(readHow(run.tables[0])).toMatch(/^changed since /);
	});
	it('puts tables that took no rows apart', () => {
		const { copied, unchanged } = splitLines(run);
		expect(copied.map((t) => t.table)).toEqual(['NETBACKUP_JOB', 'NETBACKUP_SLP']);
		expect(unchanged.map((t) => t.table)).toEqual(['RUBRIK_JOB']);
	});
	it('counts with separators, and a dash for none', () => {
		expect(rows(1520)).toBe('1,520');
		expect(rows(null)).toBe('—');
	});
});

it('names where the tables land', () => {
	expect(landing({ configured: true, block: 'default', account: 'org-acct', database: 'ANALYTICS', schema: 'BLT' })).toBe(
		'org-acct · ANALYTICS.BLT'
	);
});
