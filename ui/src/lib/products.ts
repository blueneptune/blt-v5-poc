/**
 * The products blt collects from, and blt itself: one place for each
 * one's name and colour, so every page shows a product the same way
 * (docs/ui.md, "Products").
 *
 * The colours follow each vendor's own where it publishes one (Rubrik's
 * green, Veeam's Viridis); Commvault's and NetBackup's are close to their
 * logos. They mark which product a thing belongs to - always beside its
 * name, never alone - and are never used for how a job or run went.
 */

export interface Product {
	key: string;
	label: string;
	color: string;
}

export const PRODUCTS: Product[] = [
	{ key: 'commvault', label: 'Commvault', color: '#2557d6' },
	{ key: 'netbackup', label: 'NetBackup', color: '#d61f3d' },
	{ key: 'rubrik', label: 'Rubrik', color: '#00b388' },
	{ key: 'veeam', label: 'Veeam', color: '#00d15f' },
	{ key: 'blt', label: 'blt', color: '#64748b' }
];

const BY_KEY = new Map(PRODUCTS.map((product) => [product.key, product]));
const ORDER = new Map(PRODUCTS.map((product, i) => [product.key, i]));

/** A product by its key (a source's `type`); one blt does not know
 * yet gets its own name and blt's grey. */
export function product(key: string | null | undefined): Product {
	const k = (key ?? 'blt').toLowerCase();
	return BY_KEY.get(k) ?? { key: k, label: k, color: BY_KEY.get('blt')!.color };
}

/** The product a flow belongs to, from its name: blt-<product>-...;
 * anything else is blt's own. */
export function productOfFlow(flow: string | null | undefined): Product {
	const part = (flow ?? '').split('-')[1];
	return part && BY_KEY.has(part) && part !== 'blt' ? BY_KEY.get(part)! : BY_KEY.get('blt')!;
}

/** Sorts by product, in PRODUCTS' order, then as given. */
export function productOrder(a: string, b: string): number {
	return (ORDER.get(a) ?? ORDER.size) - (ORDER.get(b) ?? ORDER.size) || a.localeCompare(b);
}

/** Splits items into product groups, in PRODUCTS' order. */
export function byProduct<T>(items: T[], keyOf: (item: T) => string): { product: Product; items: T[] }[] {
	const groups = new Map<string, T[]>();
	for (const item of items) {
		const key = product(keyOf(item)).key;
		groups.set(key, [...(groups.get(key) ?? []), item]);
	}
	return [...groups.keys()].sort(productOrder).map((key) => ({ product: product(key), items: groups.get(key)! }));
}
