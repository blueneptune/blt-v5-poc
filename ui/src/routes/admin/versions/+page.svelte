<script lang="ts">
	import { CircleCheck, TriangleAlert } from '@lucide/svelte';
	import { ago, when } from '$lib/format';
	import { compare, packageNames, summary } from '$lib/versions';

	let { data } = $props();

	const v = $derived(data.versions);
	const lines = $derived(v ? compare(v) : []);
	const allGood = $derived(lines.every((line) => !line.behind && !line.differs.length));
	const card = 'bg-card rounded-xl border p-4 shadow-sm';
</script>

<svelte:head><title>Versions · Administration · blt</title></svelte:head>

<h1 class="text-2xl font-semibold tracking-tight">Versions</h1>
<p class="text-muted-foreground mt-1 max-w-3xl text-sm">
	What each part of blt runs. The worker and each remote collector say so when they start, so a machine shows the
	versions it had at its last start. Collectors should run the same versions as blt's own worker. Upgrade one by
	installing the new release on it (docs/windows-collector.md, docs/remote-collector.md).
</p>

{#if data.problem || !v}
	<p class="text-destructive mt-4 text-sm" role="alert">Could not read the versions: {data.problem}</p>
{:else}
	<p class="mt-4 flex max-w-3xl items-start gap-2 text-sm" data-summary>
		{#if allGood}
			<CircleCheck class="mt-0.5 size-4 shrink-0 text-emerald-600 dark:text-emerald-400" aria-hidden="true" />
		{:else}
			<TriangleAlert class="mt-0.5 size-4 shrink-0 text-amber-600 dark:text-amber-400" aria-hidden="true" />
		{/if}
		<span>{summary(v, lines)}</span>
	</p>

	<div class="mt-6 grid max-w-5xl gap-4 md:grid-cols-2">
		<section class={card} data-api>
			<h2 class="font-semibold">blt</h2>
			<dl class="mt-2 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
				<dt class="text-muted-foreground">Release</dt>
				<dd class="font-medium" data-release>{v.api.blt}</dd>
				<dt class="text-muted-foreground">Database</dt>
				<dd>
					{v.api.postgres ? `Postgres ${v.api.postgres}` : 'Postgres: could not read its version'}
					{#if v.api.migration}<span class="text-muted-foreground block text-xs break-all">migration {v.api.migration}</span>{/if}
				</dd>
				<dt class="text-muted-foreground">API</dt>
				<dd>
					Python {v.api.python}
					<span class="text-muted-foreground block text-xs break-words">
						{packageNames(v.api.packages)
							.map((name) => `${name} ${v.api.packages[name]}`)
							.join(' · ')}
					</span>
				</dd>
			</dl>
		</section>

		<section class={card} data-prefect>
			<h2 class="font-semibold">Prefect server</h2>
			{#if !v.prefect.configured}
				<p class="mt-2 text-sm">The API has no Prefect (BLT_PREFECT_API_URL), so no worker or collector shows here.</p>
			{:else if v.prefect.error}
				<p class="text-destructive mt-2 text-sm break-words" role="alert">Could not reach it: {v.prefect.error}</p>
			{:else}
				<p class="mt-2 text-sm" data-prefect-version>Prefect {v.prefect.version}</p>
			{/if}
		</section>
	</div>

	<h2 class="mt-8 text-lg font-semibold">Workers and collectors</h2>
	{#if !lines.length && v.prefect.configured && !v.prefect.error}
		<p class="mt-2 max-w-3xl text-sm">
			None has reported yet. Each one reports when it starts, once it runs a release that has this page: run
			<code class="text-xs">deploy/up.sh</code>, and upgrade or restart each collector, to see them here.
		</p>
	{/if}
	<div class="mt-3 grid max-w-5xl gap-4 md:grid-cols-2">
		{#each lines as line (line.machine.key)}
			{@const m = line.machine}
			<section class={card} data-machine={m.key}>
				<h3 class="font-semibold break-words">{line.label}</h3>
				<p class="text-muted-foreground mt-0.5 text-xs">
					{m.platform} · Python {m.python} · started
					<span title={when(m.reported_at)}>{ago(m.reported_at)}</span>
				</p>
				{#if line.behind}
					<p class="mt-2 flex items-center gap-1.5 text-sm font-medium text-amber-700 dark:text-amber-300" data-behind>
						<TriangleAlert class="size-4 shrink-0" aria-hidden="true" />
						Runs {m.packages.blt}, not {v.api.blt}
					</p>
				{/if}
				<table class="mt-2 w-full text-sm">
					<thead class="sr-only">
						<tr><th>Package</th><th>Version</th></tr>
					</thead>
					<tbody>
						{#each packageNames(m.packages) as name (name)}
							{@const off = line.differs.includes(name)}
							<tr class="border-b last:border-0" data-package={name}>
								<td class="py-1 pr-3 {name === 'blt' ? 'font-medium' : ''}">{name}</td>
								<td class="py-1 text-right tabular-nums">
									{#if off}
										<span class="inline-flex items-center gap-1 font-medium text-amber-700 dark:text-amber-300" data-differs>
											<TriangleAlert class="size-3.5" aria-hidden="true" />
											{m.packages[name]}
											<span class="sr-only">(differs)</span>
										</span>
									{:else}
										{m.packages[name]}
									{/if}
								</td>
							</tr>
						{/each}
					</tbody>
				</table>
			</section>
		{/each}
	</div>
{/if}
