<script lang="ts">
	import { applyAction, enhance } from '$app/forms';
	import type { SubmitFunction } from '@sveltejs/kit';
	import { page } from '$app/state';
	import { History, LayoutGrid, List, Play, TriangleAlert } from '@lucide/svelte';
	import ProductChip from '$lib/components/ProductChip.svelte';
	import StateBar from '$lib/components/StateBar.svelte';
	import { Button } from '$lib/components/ui/button';
	import { ago, when } from '$lib/format';
	import { product } from '$lib/products';
	import {
		GROUPS,
		VIEWS,
		collectionProblem,
		collectorName,
		groupSources,
		type Grouping,
		type View
	} from '$lib/sources';

	let { data } = $props();
	const sources = $derived(
		data.sources.map((source) => ({ ...source, problem: collectionProblem(source, data.overdueHours) }))
	);
	const late = $derived(sources.filter((source) => source.problem));

	// How the page shows them, kept in the address so it can be bookmarked.
	const view = $derived<View>(
		(VIEWS as readonly string[]).includes(page.url.searchParams.get('view') ?? '')
			? (page.url.searchParams.get('view') as View)
			: 'cards'
	);
	const grouping = $derived<Grouping>(
		(GROUPS as readonly string[]).includes(page.url.searchParams.get('group') ?? '')
			? (page.url.searchParams.get('group') as Grouping)
			: 'none'
	);
	let filter = $state('');
	const shown = $derived(
		filter.trim()
			? sources.filter((s) =>
					[s.name, s.type, product(s.type).label, collectorName(s.collector)].some((v) =>
						v.toLowerCase().includes(filter.trim().toLowerCase())
					)
				)
			: sources
	);
	const groups = $derived(groupSources(shown, grouping));
	const most = $derived(Math.max(1, ...sources.map((s) => s.week?.total ?? 0)));

	function link(changes: Record<string, string>): string {
		const params = new URLSearchParams(page.url.searchParams);
		for (const [key, value] of Object.entries(changes)) {
			if (value === (key === 'view' ? 'cards' : 'none')) params.delete(key);
			else params.set(key, value);
		}
		const query = params.toString();
		return query ? `?${query}` : '?';
	}
	const chip = (on: boolean) =>
		`inline-flex items-center gap-1 rounded-full border px-3 py-1 text-xs font-medium ${on ? 'bg-accent text-accent-foreground' : 'text-muted-foreground hover:bg-accent'}`;
	const GROUP_LABELS: Record<Grouping, string> = { none: 'None', product: 'Product', collector: 'Collector' };
	const COLLECTOR_STATUS: Record<string, string> = {
		online: 'text-emerald-700 dark:text-emerald-300',
		offline: 'text-destructive',
		paused: 'text-amber-700 dark:text-amber-300',
		'never seen': 'text-muted-foreground'
	};

	type Outcome = { started?: { label: string; id: string; name: string }; message?: string };
	// Per card, by type/name: its Run menu open, a run starting, and how
	// the last one went.
	let menus = $state<Record<string, boolean>>({});
	let pending = $state<Record<string, boolean>>({});
	let outcomes = $state<Record<string, Outcome>>({});

	/** Starts a run in place: the page stays, and the card says how it went. */
	function runner(key: string): SubmitFunction {
		return ({ cancel }) => {
			if (pending[key]) return cancel();
			pending[key] = true;
			delete outcomes[key];
			return async ({ result, update }) => {
				pending[key] = false;
				if (result.type === 'success' || result.type === 'failure') {
					outcomes[key] = (result.data ?? {}) as Outcome;
					menus[key] = false;
					// The cards' figures again, keeping the page where it is.
					await update({ reset: false });
				} else if (result.type === 'error') {
					outcomes[key] = { message: result.error?.message ?? 'The run did not start.' };
				} else await applyAction(result);
			};
		};
	}
</script>

<h1 class="text-2xl font-semibold tracking-tight">Sources</h1>
<p class="text-muted-foreground mt-1 text-sm">
	Every system blt collects from. Adding one here comes with data sources (docs/vision.md 4.2).
</p>

{#if late.length}
	<div
		class="mt-4 flex items-start gap-2 rounded-xl border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-200"
		role="alert"
	>
		<TriangleAlert class="mt-0.5 size-4 shrink-0" />
		<ul class="space-y-1">
			{#each late as source (source.id)}
				<li><a href="#source-{source.id}" class="underline-offset-2 hover:underline">{source.problem?.banner}</a></li>
			{/each}
		</ul>
	</div>
{/if}

<div class="mt-6 flex flex-wrap items-center gap-2" data-source-views>
	<a href={link({ view: 'cards' })} class={chip(view === 'cards')} aria-current={view === 'cards' ? 'true' : undefined}
		><LayoutGrid class="size-3.5" /> Cards</a
	>
	<a href={link({ view: 'list' })} class={chip(view === 'list')} aria-current={view === 'list' ? 'true' : undefined}
		><List class="size-3.5" /> List</a
	>
	<span class="text-muted-foreground ml-3 text-xs">Group by</span>
	{#each GROUPS as g (g)}
		<a href={link({ group: g })} class={chip(grouping === g)} aria-current={grouping === g ? 'true' : undefined}
			>{GROUP_LABELS[g]}</a
		>
	{/each}
	<input
		type="search"
		bind:value={filter}
		placeholder="Filter sources"
		aria-label="Filter sources"
		class="bg-background ml-auto h-8 w-48 rounded-md border px-2 text-sm"
	/>
</div>

{#snippet card(source: (typeof sources)[number])}
	{@const key = `${source.type}/${source.name}`}
	{@const runs = data.runs?.[source.type] ?? []}
	{@const outcome = outcomes[key]}
	<div
		id="source-{source.id}"
		class="flex flex-col rounded-xl border border-l-4 hover:shadow-sm {source.problem
			? 'border-amber-300 bg-amber-50 dark:border-amber-800 dark:bg-amber-950/40'
			: 'bg-card'}"
		style="border-left-color: {product(source.type).color}"
		data-overdue={source.problem ? true : undefined}
		data-source={key}
	>
		<a href="/jobs?kind=all&window=7d&source={source.name}" class="block flex-1 rounded-xl p-4">
			<div class="flex items-baseline justify-between gap-2">
				<h2 class="font-medium">{source.name}</h2>
				<ProductChip key={source.type} />
			</div>
			{#if source.problem}
				<p class="mt-1 flex items-start gap-1 text-xs text-amber-900 dark:text-amber-200">
					<TriangleAlert class="mt-px size-3.5 shrink-0" />
					{source.problem.card}
				</p>
			{:else}
				<p class="text-muted-foreground mt-1 text-xs">
					{source.last_collected_at ? `Last collected ${ago(source.last_collected_at)}` : 'Not collected yet'}
				</p>
			{/if}
			<p class="text-muted-foreground mt-3 text-xs">Jobs, last 7 days</p>
			{#if source.week}
				<div class="mt-1 flex items-center gap-2">
					<div class="flex-1"><StateBar states={source.week.states} total={source.week.total} /></div>
					<span class="text-sm tabular-nums">{source.week.total}</span>
				</div>
			{:else}
				<p class="mt-1 text-sm">none</p>
			{/if}
			<p class="text-muted-foreground mt-3 text-xs">
				Collected since {when(source.created_at)}{#if source.collector}
					· by {collectorName(source.collector)}{/if}
			</p>
		</a>
		{#if data.admin}
			<a
				href="/admin/sources/{source.type}/{encodeURIComponent(source.name)}#collection-runs"
				class="text-muted-foreground hover:text-foreground inline-flex items-center gap-1 border-t px-4 py-2 text-xs font-medium"
				data-collection-runs
			>
				<History class="size-3.5" /> Collection runs
			</a>
		{/if}
		{#if runs.length}
			<form method="POST" action="?/run" use:enhance={runner(key)} class="border-t px-4 py-2 text-sm">
				<input type="hidden" name="type" value={source.type} />
				<input type="hidden" name="name" value={source.name} />
				<details bind:open={menus[key]}>
					<summary
						class="text-muted-foreground hover:text-foreground inline-flex cursor-pointer items-center gap-1 rounded-md py-1 text-xs font-medium select-none"
					>
						<Play class="size-3.5" /> Run now…
					</summary>
					<div class="flex flex-wrap gap-2 pt-1 pb-1" role="group" aria-label="Run now for {source.name}">
						{#each runs as run (run.id)}
							<Button
								type="submit"
								name="deployment"
								value={run.id}
								size="sm"
								variant="outline"
								disabled={pending[key]}
							>
								{run.label}
							</Button>
						{/each}
					</div>
				</details>
				<p aria-live="polite" class="text-xs empty:hidden">
					{#if pending[key]}
						<span class="text-muted-foreground">Starting…</span>
					{:else if outcome?.started}
						<span class="text-emerald-700 dark:text-emerald-300" data-run-started>
							{outcome.started.label} run started:
							<a href="/admin/runs/{outcome.started.id}" class="font-medium underline-offset-2 hover:underline"
								>{outcome.started.name}</a
							>
						</span>
					{:else if outcome?.message}
						<span class="text-destructive" role="alert">{outcome.message}</span>
					{/if}
				</p>
			</form>
		{/if}
	</div>
{/snippet}

{#snippet list(rows: typeof sources)}
	<div class="bg-card mt-3 overflow-x-auto rounded-xl border shadow-sm">
		<table class="w-full text-sm">
			<thead class="text-muted-foreground border-b text-left text-xs">
				<tr>
					<th class="px-4 py-2 font-medium">Source</th>
					<th class="px-4 py-2 font-medium">Product</th>
					<th class="px-4 py-2 font-medium">Collector</th>
					<th class="px-4 py-2 font-medium">Last collected</th>
					<th class="px-4 py-2 font-medium">Jobs, last 7 days</th>
					{#if data.admin}<th class="px-4 py-2 font-medium"><span class="sr-only">Runs</span></th>{/if}
				</tr>
			</thead>
			<tbody class="striped">
				{#each rows as source (source.id)}
					<tr
						class="border-b last:border-0 {source.problem ? 'bg-amber-50 dark:bg-amber-950/40' : ''}"
						id="source-{source.id}"
						data-source-row="{source.type}/{source.name}"
						data-overdue={source.problem ? true : undefined}
					>
						<td class="border-l-4 px-4 py-2" style="border-left-color: {product(source.type).color}">
							<a href="/jobs?kind=all&window=7d&source={source.name}" class="font-medium hover:underline">{source.name}</a>
						</td>
						<td class="px-4 py-2"><ProductChip key={source.type} /></td>
						<td class="text-muted-foreground px-4 py-2 whitespace-nowrap">{collectorName(source.collector)}</td>
						<td class="px-4 py-2 whitespace-nowrap">
							{#if source.problem}
								<span class="inline-flex items-center gap-1 text-xs text-amber-900 dark:text-amber-200">
									<TriangleAlert class="size-3.5 shrink-0" />{source.problem.card}
								</span>
							{:else}
								<span class="text-muted-foreground text-xs">
									{source.last_collected_at ? ago(source.last_collected_at) : 'Not collected yet'}
								</span>
							{/if}
						</td>
						<td class="px-4 py-2">
							{#if source.week}
								<div class="flex min-w-40 items-center gap-2">
									<div class="flex-1"><StateBar states={source.week.states} total={source.week.total} scale={most} /></div>
									<span class="w-14 text-right tabular-nums">{source.week.total}</span>
								</div>
							{:else}
								<span class="text-muted-foreground">none</span>
							{/if}
						</td>
						{#if data.admin}
							<td class="px-4 py-2 text-right whitespace-nowrap">
								<a
									href="/admin/sources/{source.type}/{encodeURIComponent(source.name)}#collection-runs"
									class="text-muted-foreground hover:text-foreground inline-flex items-center gap-1 text-xs font-medium"
									data-collection-runs
								>
									<History class="size-3.5" /> Collection runs
								</a>
							</td>
						{/if}
					</tr>
				{/each}
			</tbody>
		</table>
	</div>
{/snippet}

{#each groups as group (group.key)}
	<section class="mt-6" data-source-group={group.key}>
		{#if group.title}
			<h2 class="flex items-center gap-2 text-lg font-semibold">
				{#if group.product}
					<span class="size-3 rounded-full" style="background-color: {group.product.color}" aria-hidden="true"></span>
				{/if}
				{group.title}
				<span class="text-muted-foreground text-sm font-normal">
					{group.items.length}
					{group.items.length === 1 ? 'source' : 'sources'}{#if group.items.some((s) => s.problem)}
						· <span class="text-amber-700 dark:text-amber-300">{group.items.filter((s) => s.problem).length} overdue</span>{/if}
				</span>
				{#if group.collector && data.collectors[group.collector]}
					<span class="text-sm font-normal {COLLECTOR_STATUS[data.collectors[group.collector]] ?? ''}" data-collector-status>
						{data.collectors[group.collector]}
					</span>
				{/if}
			</h2>
		{/if}
		{#if view === 'list'}
			{@render list(group.items)}
		{:else}
			<div class="mt-3 grid gap-4 md:grid-cols-2 xl:grid-cols-3">
				{#each group.items as source (source.id)}
					{@render card(source)}
				{/each}
			</div>
		{/if}
	</section>
{:else}
	<p class="text-muted-foreground mt-6 text-sm">Nothing collected yet.</p>
{/each}
{#if sources.length && !shown.length}
	<p class="text-muted-foreground mt-6 text-sm">No source matches “{filter}”.</p>
{/if}
