/**
 * What the sources page says about a source's collection (docs/ui.md,
 * "Overdue sources"): nothing when it is on time; otherwise a sentence
 * for the banner and a short line for its card.
 */
import { ago } from './format';

export interface Collection {
	name: string;
	type: string;
	overdue: boolean;
	jobs_overdue?: boolean;
	last_collected_at?: string | null;
	last_jobs_collected_at?: string | null;
	last_jobs_status?: string | null;
	last_inventory_status?: string | null;
}

export interface Problem {
	banner: string;
	card: string;
}

export function collectionProblem(source: Collection, hours: number, now: Date = new Date()): Problem | null {
	const who = `${source.name} (${source.type})`;
	if (source.overdue) {
		const at = source.last_collected_at;
		return {
			banner: `${who} has not been collected in over ${hours} h (${at ? `last ${ago(at, now)}` : 'never'}).`,
			card: `Overdue: ${at ? `last collected ${ago(at, now)}` : 'never collected'}`
		};
	}
	if (source.jobs_overdue) {
		const failing = source.last_jobs_status === 'failed';
		const what = failing ? 'job collection is failing' : `job collection has not succeeded in over ${hours} h`;
		const inventory = source.last_inventory_status === 'succeeded' ? ' while inventory is succeeding' : '';
		const last = source.last_jobs_collected_at
			? `jobs last collected ${ago(source.last_jobs_collected_at, now)}`
			: 'no jobs collected yet';
		return {
			banner: `Source ${who}: ${what}${inventory} (${last}). Please investigate.`,
			card: `${failing ? 'Job collection failing' : 'Job collection overdue'}: ${last}${inventory ? '; inventory OK' : ''}`
		};
	}
	return null;
}

/** A deployment as GET /v1/admin/deployments gives it, as far as the
 * run-from-a-source helpers need. */
export interface SourceDeployment {
	id: string;
	name: string;
	flow_name: string;
	source_parameter?: { name: string; source_type: string; many: boolean } | null;
}

/** A run that can be started for one source, from its card. */
export interface SourceRun {
	id: string;
	label: string;
	parameter: string;
}

/** What each per-source flow does, in a word or two, in the order a
 * card lists them. A flow not named here comes after them, by its own
 * name. */
const RUN_LABELS: [string, string][] = [
	['blt-collect-commcell', 'Jobs'],
	['blt-rubrik-collect-account', 'Jobs'],
	['blt-netbackup-jobs-primary', 'Jobs'],
	['blt-inventory-commcell', 'Inventory'],
	['blt-rubrik-inventory-account', 'Inventory'],
	['blt-netbackup-inventory-primary', 'Inventory'],
	['blt-storage-commcell', 'Storage'],
	['blt-netbackup-storage-primary', 'Storage'],
	['blt-commvault-check', 'Check'],
	['blt-rubrik-check', 'Check'],
	['blt-netbackup-check', 'Check'],
	['blt-backfill', 'Backfill history']
];
const ORDER = new Map(RUN_LABELS.map(([flow], i) => [flow, i]));
const LABEL = new Map(RUN_LABELS);

/** The runs that can be started for one source of this product: every
 * deployment whose flow takes exactly one of its sources (the API says
 * which parameter that is). Parents that take a list are left out: their
 * per-source runs are here already. */
export function runsFor(deployments: SourceDeployment[], type: string): SourceRun[] {
	return deployments
		.filter((d) => d.source_parameter && !d.source_parameter.many && d.source_parameter.source_type === type)
		.sort(
			(a, b) =>
				(ORDER.get(a.flow_name) ?? ORDER.size) - (ORDER.get(b.flow_name) ?? ORDER.size) ||
				a.flow_name.localeCompare(b.flow_name)
		)
		.map((d) => ({
			id: d.id,
			label: LABEL.get(d.flow_name) ?? `${d.flow_name} / ${d.name}`,
			parameter: d.source_parameter!.name
		}));
}

/** What a source's run collects, in a word or two, from its flow. */
export function runKind(flow: string | null | undefined): string {
	return (flow && LABEL.get(flow)) ?? flow ?? 'unknown';
}
