import { describe, expect, it } from 'vitest';
import { byProduct, product, productOfFlow, PRODUCTS } from './products';
import { collectorName, groupSources } from './sources';

describe('products', () => {
	it('gives each product one colour of its own', () => {
		expect(new Set(PRODUCTS.map((p) => p.color)).size).toBe(PRODUCTS.length);
		expect(product('rubrik').label).toBe('Rubrik');
		// One blt does not know yet keeps its name, in blt's grey.
		expect(product('cohesity')).toEqual({ key: 'cohesity', label: 'cohesity', color: product('blt').color });
	});

	it('finds a flow’s product in its name', () => {
		expect(productOfFlow('blt-commvault-collect-jobs').key).toBe('commvault');
		expect(productOfFlow('blt-netbackup-check').key).toBe('netbackup');
		expect(productOfFlow('blt-snowflake-mirror').key).toBe('blt');
		expect(productOfFlow(null).key).toBe('blt');
	});

	it('groups in the products’ order', () => {
		const groups = byProduct(['rubrik', 'blt', 'commvault', 'rubrik'], (k) => k);
		expect(groups.map((g) => [g.product.key, g.items.length])).toEqual([
			['commvault', 1],
			['rubrik', 2],
			['blt', 1]
		]);
	});
});

describe('source groups', () => {
	const sources = [
		{ type: 'netbackup', name: 'b', collector: 'tools01' },
		{ type: 'commvault', name: 'a', collector: 'default' },
		{ type: 'rubrik', name: 'c', collector: null },
		{ type: 'commvault', name: 'd', collector: 'tools01' }
	];

	it('puts blt’s own worker first and the not known last', () => {
		const groups = groupSources(sources, 'collector');
		expect(groups.map((g) => [g.title, g.items.map((s) => s.name)])).toEqual([
			["blt's own worker", ['a']],
			['tools01', ['b', 'd']],
			['Collector not known', ['c']]
		]);
		expect(collectorName('default')).toBe("blt's own worker");
	});

	it('groups by product, or not at all', () => {
		expect(groupSources(sources, 'product').map((g) => g.title)).toEqual(['Commvault', 'NetBackup', 'Rubrik']);
		const [all] = groupSources(sources, 'none');
		expect(all.title).toBe('');
		expect(all.items).toHaveLength(4);
	});
});
