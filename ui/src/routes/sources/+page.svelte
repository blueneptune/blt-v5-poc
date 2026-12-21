<script lang="ts">
	import { applyAction, enhance } from '$app/forms';
	import type { SubmitFunction } from '@sveltejs/kit';
	import { History, Play, TriangleAlert } from '@lucide/svelte';
	import StateBar from '$lib/components/StateBar.svelte';
	import { Button } from '$lib/components/ui/button';
	import { ago, when } from '$lib/format';
	import { collectionProblem } from '$lib/sources';

	let { data } = $props();
	const sources = $derived(
		data.sources.map((source) => ({ ...source, problem: collectionProblem(source, data.overdueHours) }))
	);
	const late = $derived(sources.filter((source) => source.problem));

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

<div class="mt-6 grid gap-4 md:grid-cols-2 xl:grid-cols-3">
	{#each sources as source (source.id)}
		{@const key = `${source.type}/${source.name}`}
		{@const runs = data.runs?.[source.type] ?? []}
		{@const outcome = outcomes[key]}
		<div
			id="source-{source.id}"
			class="flex flex-col rounded-xl border hover:shadow-sm {source.problem
				? 'border-amber-300 bg-amber-50 dark:border-amber-800 dark:bg-amber-950/40'
				: 'bg-card'}"
			data-overdue={source.problem ? true : undefined}
			data-source={key}
		>
			<a href="/jobs?kind=all&window=7d&source={source.name}" class="block flex-1 rounded-xl p-4">
				<div class="flex items-baseline justify-between gap-2">
					<h2 class="font-medium">{source.name}</h2>
					<span class="text-muted-foreground text-xs">{source.type}</span>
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
				<p class="text-muted-foreground mt-3 text-xs">Collected since {when(source.created_at)}</p>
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
	{:else}
		<p class="text-muted-foreground text-sm">Nothing collected yet.</p>
	{/each}
</div>
