<script lang="ts">
	import { page } from '$app/state';
	import RunBadge from '$lib/components/RunBadge.svelte';
	import { duration, when } from '$lib/format';
	import { runKind } from '$lib/sources';
	import type { components } from '$lib/api/schema';

	type Run = components['schemas']['FlowRunOut'];
	let {
		runs,
		offset,
		next,
		problem
	}: { runs: Run[]; offset: number; next: number | null; problem: string | null } = $props();

	function link(from: number | null): string {
		const params = new URLSearchParams(page.url.searchParams);
		params.delete('run');
		if (from) params.set('runs_from', String(from));
		else params.delete('runs_from');
		const query = params.toString();
		return `${query ? `?${query}` : '?'}#collection-runs`;
	}
</script>

<section id="collection-runs" class="bg-card mt-6 max-w-5xl rounded-xl border shadow-sm" data-source-runs>
	<div class="flex flex-wrap items-baseline gap-3 px-5 pt-5">
		<h2 class="font-medium">Collection runs</h2>
		<p class="text-muted-foreground text-sm">
			Every run for this source, newest first: its jobs, inventory and storage collections, and its checks.
		</p>
	</div>
	{#if problem}
		<p class="text-destructive px-5 pt-3 text-sm" role="alert">Could not read its runs: {problem}</p>
	{/if}
	<div class="mt-3 overflow-x-auto">
		<table class="w-full text-sm">
			<thead class="text-muted-foreground border-y text-left text-xs">
				<tr>
					<th class="px-5 py-2 font-medium">State</th>
					<th class="px-5 py-2 font-medium">Collects</th>
					<th class="px-5 py-2 font-medium">Run</th>
					<th class="px-5 py-2 font-medium">Started</th>
					<th class="px-5 py-2 font-medium">Took</th>
				</tr>
			</thead>
			<tbody class="striped">
				{#each runs as run (run.id)}
					<tr class="border-b last:border-0" data-source-run={run.id}>
						<td class="px-5 py-2"><RunBadge type={run.state_type} name={run.state_name} /></td>
						<td class="px-5 py-2">{runKind(run.flow_name)}</td>
						<td class="px-5 py-2">
							<a href="/admin/runs/{run.id}" class="font-medium hover:underline">{run.name}</a>
							{#if run.message && (run.state_type === 'FAILED' || run.state_type === 'CRASHED')}
								<p class="text-muted-foreground mt-0.5 line-clamp-2 max-w-md text-xs break-words">{run.message}</p>
							{/if}
						</td>
						<td class="px-5 py-2 whitespace-nowrap">{when(run.start_time ?? run.expected_start_time)}</td>
						<td class="px-5 py-2 tabular-nums">{duration(run.start_time, run.end_time)}</td>
					</tr>
				{:else}
					<tr>
						<td colspan="5" class="text-muted-foreground px-5 py-6 text-center">
							{offset ? 'No older runs.' : 'No runs for this source yet.'}
						</td>
					</tr>
				{/each}
			</tbody>
		</table>
	</div>
	{#if offset || next !== null}
		<div class="flex gap-4 border-t px-5 py-3 text-sm">
			{#if offset}<a href={link(null)} class="underline" data-runs-newest>Newest</a>{/if}
			{#if next !== null}<a href={link(next)} class="underline" data-runs-older>Older</a>{/if}
		</div>
	{/if}
</section>
