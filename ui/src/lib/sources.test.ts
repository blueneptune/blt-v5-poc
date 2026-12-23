import { describe, expect, it } from 'vitest';
import { collectionProblem, runKind, runsFor, type SourceDeployment } from './sources';

const now = new Date('2026-11-23T12:00:00Z');
const hoursAgo = (h: number) => new Date(now.getTime() - h * 3_600_000).toISOString();
const base = { name: 'bob', type: 'netbackup', overdue: false, jobs_overdue: false };

describe('collection problems', () => {
	it('say nothing when collection is on time', () => {
		expect(collectionProblem({ ...base, last_collected_at: hoursAgo(1) }, 12, now)).toBeNull();
	});

	it('call a source not collected at all overdue', () => {
		const problem = collectionProblem({ ...base, overdue: true, jobs_overdue: true, last_collected_at: hoursAgo(26) }, 12, now);
		expect(problem).toEqual({
			banner: 'bob (netbackup) has not been collected in over 12 h (last 26 h ago).',
			card: 'Overdue: last collected 26 h ago'
		});
	});

	it('tell job collection failing apart from inventory succeeding', () => {
		const source = {
			...base,
			jobs_overdue: true,
			last_jobs_collected_at: hoursAgo(30),
			last_jobs_status: 'failed',
			last_inventory_status: 'succeeded'
		};
		expect(collectionProblem(source, 12, now)).toEqual({
			banner:
				'Source bob (netbackup): job collection is failing while inventory is succeeding (jobs last collected 30 h ago). Please investigate.',
			card: 'Job collection failing: jobs last collected 30 h ago; inventory OK'
		});
	});

	it('do not say failing when the job runs did not fail', () => {
		const source = { ...base, jobs_overdue: true, last_jobs_status: 'running', last_inventory_status: 'succeeded' };
		expect(collectionProblem(source, 12, now)?.banner).toBe(
			'Source bob (netbackup): job collection has not succeeded in over 12 h while inventory is succeeding (no jobs collected yet). Please investigate.'
		);
	});
});

describe('runs for a source', () => {
	const d = (id: string, flow_name: string, source_parameter: SourceDeployment['source_parameter']): SourceDeployment => ({
		id,
		name: 'x',
		flow_name,
		source_parameter
	});
	const deployments = [
		d('1', 'blt-commvault-collect-jobs', { name: 'commcells', source_type: 'commvault', many: true }),
		d('2', 'blt-commvault-check', { name: 'commcell', source_type: 'commvault', many: false }),
		d('3', 'blt-commvault-inventory-commcell', { name: 'commcell', source_type: 'commvault', many: false }),
		d('4', 'blt-netbackup-jobs-primary', { name: 'primary', source_type: 'netbackup', many: false }),
		d('5', 'blt-netbackup-fetch-ca', null),
		d('6', 'blt-something-new', { name: 'commcell', source_type: 'commvault', many: false }),
		d('7', 'blt-commvault-jobs-commcell', { name: 'commcell', source_type: 'commvault', many: false })
	];

	it('are the one-source deployments for its product, in a sensible order, with their parameter', () => {
		expect(runsFor(deployments, 'commvault')).toEqual([
			{ id: '7', label: 'Jobs', parameter: 'commcell' },
			{ id: '3', label: 'Inventory', parameter: 'commcell' },
			{ id: '2', label: 'Check', parameter: 'commcell' },
			{ id: '6', label: 'blt-something-new / x', parameter: 'commcell' }
		]);
		expect(runsFor(deployments, 'netbackup')).toEqual([{ id: '4', label: 'Jobs', parameter: 'primary' }]);
		expect(runsFor(deployments, 'rubrik')).toEqual([]);
	});
});

describe('runKind', () => {
	it('says what a run collects, from its flow', () => {
		expect(runKind('blt-commvault-jobs-commcell')).toBe('Jobs');
		expect(runKind('blt-netbackup-storage-primary')).toBe('Storage');
		expect(runKind('blt-rubrik-check')).toBe('Check');
		expect(runKind('blt-something-new')).toBe('blt-something-new');
		expect(runKind(null)).toBe('unknown');
	});
});

describe('runs under the flows’ old names', () => {
	it('are still labelled', () => {
		expect(runKind('blt-collect-commcell')).toBe('Jobs');
		expect(runKind('blt-commvault-jobs-commcell')).toBe('Jobs');
		expect(runKind('blt-backfill')).toBe('Backfill history');
	});
});
