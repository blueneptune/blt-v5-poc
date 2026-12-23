/**
 * What the sources page says about a source's collection (docs/ui.md,
 * "Overdue sources"): nothing when it is on time; otherwise a sentence
 * for the banner and a short line for its card.
 */
import { ago } from './format';
import { byProduct, type Product } from './products';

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
	['blt-commvault-jobs-commcell', 'Jobs'],
	['blt-rubrik-jobs-account', 'Jobs'],
	['blt-netbackup-jobs-primary', 'Jobs'],
	['blt-commvault-inventory-commcell', 'Inventory'],
	['blt-rubrik-inventory-account', 'Inventory'],
	['blt-netbackup-inventory-primary', 'Inventory'],
	['blt-commvault-storage-commcell', 'Storage'],
	['blt-netbackup-storage-primary', 'Storage'],
	['blt-commvault-check', 'Check'],
	['blt-rubrik-check', 'Check'],
	['blt-netbackup-check', 'Check'],
	['blt-commvault-backfill', 'Backfill history']
];
const ORDER = new Map(RUN_LABELS.map(([flow], i) => [flow, i]));
// Flows' names before 2026.12.22.1 (blt.flows.retired), for runs from then.
const RETIRED: [string, string][] = [
	['blt-collect-commcell', 'Jobs'],
	['blt-rubrik-collect-account', 'Jobs'],
	['blt-inventory-commcell', 'Inventory'],
	['blt-storage-commcell', 'Storage'],
	['blt-backfill', 'Backfill history']
];
const LABEL = new Map([...RUN_LABELS, ...RETIRED]);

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

/** How the sources page groups its sources. */
export const GROUPS = ['none', 'product', 'collector'] as const;
export type Grouping = (typeof GROUPS)[number];
export const VIEWS = ['cards', 'list'] as const;
export type View = (typeof VIEWS)[number];

export interface SourceGroup<T> {
	key: string;
	/** Its heading; empty when not grouped. */
	title: string;
	/** The product it is, when grouped by product. */
	product?: Product;
	/** The collector's queue, when grouped by collector; null: not known. */
	collector?: string | null;
	items: T[];
}

/** A collector's name as people read it: `default` is blt's own worker. */
export function collectorName(collector: string | null | undefined): string {
	return collector === 'default' ? "blt's own worker" : (collector ?? 'Collector not known');
}

/** The sources, grouped: by product (in PRODUCTS' order), by collector
 * (blt's own worker first, not known last), or all in one. */
export function groupSources<T extends { type: string; collector?: string | null }>(
	sources: T[],
	grouping: Grouping
): SourceGroup<T>[] {
	if (grouping === 'product')
		return byProduct(sources, (s) => s.type).map((g) => ({
			key: g.product.key,
			title: g.product.label,
			product: g.product,
			items: g.items
		}));
	if (grouping === 'collector') {
		const groups = new Map<string, T[]>();
		for (const source of sources) {
			const key = source.collector ?? '';
			groups.set(key, [...(groups.get(key) ?? []), source]);
		}
		const rank = (key: string) => (key === 'default' ? 0 : key === '' ? 2 : 1);
		return [...groups.keys()]
			.sort((a, b) => rank(a) - rank(b) || a.localeCompare(b))
			.map((key) => ({ key: key || 'unknown', title: collectorName(key || null), collector: key || null, items: groups.get(key)! }));
	}
	return [{ key: 'all', title: '', items: sources }];
}
