<script lang="ts">
	import { enhance } from '$app/forms';
	import { ChevronRight, Play } from '@lucide/svelte';
	import { Button } from '$lib/components/ui/button';
	import RunBadge from '$lib/components/RunBadge.svelte';
	import { cronText } from '$lib/admin';
	import { ago, duration, until, when } from '$lib/format';
	import { readHow, rows, splitLines } from '$lib/snowflake';

	let { data, form } = $props();

	// Which runs are open (the newest is, until closed), and which show
	// their tables that took no rows.
	let open = $state<Record<string, boolean>>({});
	let unchangedShown = $state<Record<string, boolean>>({});
	const isOpen = (id: string) => open[id] ?? id === data.runs[0]?.id;

	const d = $derived(data.deployment);
	const t = $derived(data.target);
	const card = 'bg-card rounded-xl border p-4 shadow-sm';
</script>

<svelte:head><title>Snowflake · Administration · blt</title></svelte:head>

<h1 class="text-2xl font-semibold tracking-tight">Snowflake mirror</h1>
<p class="text-muted-foreground mt-1 max-w-3xl text-sm">
	Copies every blt table, and the assets with their verdicts, into Snowflake. Each run copies only the rows that
	changed since the last one, and reads a table whole the first time, or when asked. Times are in your own zone.
</p>

{#if form?.message}
	<p class="text-destructive mt-4 text-sm" role="alert">{form.message}</p>
{/if}

<div class="mt-6 grid max-w-5xl gap-4 md:grid-cols-2">
	<section class={card} data-target>
		<h2 class="font-semibold">Copies to</h2>
		{#if data.targetProblem}
			<p class="text-destructive mt-2 text-sm" role="alert">Could not read where it copies to: {data.targetProblem}</p>
		{:else if !t?.configured}
			<p class="mt-2 text-sm">
				Not set up yet, so scheduled runs do nothing. Run <code class="text-xs">deploy/snowflake.sh check</code>, then
				<code class="text-xs">deploy/snowflake.sh setup</code> on the blt host (docs/snowflake.md).
			</p>
		{:else}
			<dl class="mt-2 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
				<dt class="text-muted-foreground">Account</dt>
				<dd class="break-all">{t.account ?? '—'}</dd>
				<dt class="text-muted-foreground">Database</dt>
				<dd class="break-all" data-database>{t.database ?? '—'}</dd>
				<dt class="text-muted-foreground">Schema</dt>
				<dd class="break-all" data-schema>{t.schema ?? '—'}</dd>
				<dt class="text-muted-foreground">Warehouse</dt>
				<dd class="break-all">{t.warehouse ?? '—'}</dd>
				<dt class="text-muted-foreground">User</dt>
				<dd class="break-all">{t.user ?? '—'}{t.role ? `, role ${t.role}` : ''}</dd>
				{#if t.table_prefix}
					<dt class="text-muted-foreground">Table prefix</dt>
					<dd class="break-all">{t.table_prefix}</dd>
				{/if}
			</dl>
			<p class="text-muted-foreground mt-2 text-xs">
				Saved in Prefect by <code>deploy/snowflake.sh setup</code>; run it again to change these or the key.
			</p>
		{/if}
	</section>

	<section class={card} data-schedule>
		<h2 class="font-semibold">Schedule</h2>
		{#if data.schedulesProblem}
			<p class="text-destructive mt-2 text-sm" role="alert">Could not read the schedule: {data.schedulesProblem}</p>
		{:else if !d}
			<p class="mt-2 text-sm">Prefect has no blt-snowflake-mirror deployment yet: the worker registers it when it starts.</p>
		{:else}
			<dl class="mt-2 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
				<dt class="text-muted-foreground">Runs</dt>
				<dd data-cron>
					{#each d.schedules as s, i (i)}
						<span class="block {s.active ? '' : 'text-muted-foreground line-through'}">
							{s.cron ? cronText(s.cron, s.timezone) : `every ${s.interval_seconds}s`}
						</span>
					{:else}
						by hand
					{/each}
					{#if d.paused}<span class="block text-xs font-medium text-amber-700 dark:text-amber-300">paused</span>{/if}
				</dd>
				<dt class="text-muted-foreground">Next</dt>
				<dd data-next>
					{#if d.paused || !d.next_run}
						<span class="text-muted-foreground">—</span>
					{:else}
						{when(d.next_run.expected_start_time)}
						<span class="text-muted-foreground">({until(d.next_run.expected_start_time)})</span>
					{/if}
				</dd>
				<dt class="text-muted-foreground">Last</dt>
				<dd>
					{#if d.last_run}
						<a href="/admin/runs/{d.last_run.id}" class="inline-flex items-center gap-2 hover:underline">
							<RunBadge type={d.last_run.state_type} name={d.last_run.state_name} />
							<span class="text-muted-foreground text-xs">{ago(d.last_run.start_time ?? d.last_run.expected_start_time)}</span>
						</a>
					{:else}
						<span class="text-muted-foreground">never</span>
					{/if}
				</dd>
			</dl>
			<div class="mt-3 flex flex-wrap items-center gap-2">
				<form method="POST" action="?/run" use:enhance class="flex flex-wrap items-center gap-3">
					<Button type="submit" size="sm"><Play class="size-3.5" /> Run now</Button>
					<label class="flex items-center gap-1.5 text-xs">
						<input type="checkbox" name="full" /> Read every table whole
					</label>
				</form>
				{#if d.schedules.length}
					<form method="POST" action="?/pause" use:enhance class="ml-auto">
						<input type="hidden" name="paused" value={String(!d.paused)} />
						<Button type="submit" size="sm" variant="outline">{d.paused ? 'Resume' : 'Pause'}</Button>
					</form>
				{/if}
			</div>
		{/if}
	</section>
</div>

<h2 class="mt-8 text-lg font-semibold">Runs</h2>
<p class="text-muted-foreground mt-1 text-sm">Newest first. Open a run for its line per table.</p>

{#if data.runsProblem}
	<p class="text-destructive mt-3 text-sm" role="alert">Could not read the runs: {data.runsProblem}</p>
{:else if !data.runs.length}
	<p class="mt-3 text-sm">No runs recorded yet. Each run, scheduled or by hand, shows here once it ends.</p>
{:else}
	<div class="bg-card relative mt-3 max-w-5xl overflow-x-auto rounded-xl border shadow-sm">
		<table class="w-full text-sm">
			<thead class="text-muted-foreground border-b text-left text-xs">
				<tr>
					<th class="px-4 py-2 font-medium">Started</th>
					<th class="px-4 py-2 font-medium">Result</th>
					<th class="px-4 py-2 text-right font-medium">Took</th>
					<th class="px-4 py-2 text-right font-medium">Tables</th>
					<th class="px-4 py-2 text-right font-medium">Rows copied</th>
					<th class="px-4 py-2 text-right font-medium">Assets</th>
					<th class="px-4 py-2 font-medium"><span class="sr-only">Log</span></th>
				</tr>
			</thead>
			<tbody>
				{#each data.runs as run (run.id)}
					{@const shown = isOpen(run.id)}
					{@const lines = splitLines(run)}
					<tr class="border-b last:border-0" data-run={run.id}>
						<td class="px-4 py-2 whitespace-nowrap">
							<button
								type="button"
								class="inline-flex items-center gap-1 font-medium hover:underline"
								aria-expanded={shown}
								onclick={() => (open[run.id] = !shown)}
							>
								<ChevronRight class="size-3.5 transition-transform {shown ? 'rotate-90' : ''}" />
								{when(run.started_at)}
							</button>
						</td>
						<td class="px-4 py-2 whitespace-nowrap">
							<RunBadge
								type={run.state === 'completed' ? 'COMPLETED' : 'FAILED'}
								name={run.state === 'completed' ? 'Completed' : 'Failed'}
							/>
							{#if run.full}<span class="text-muted-foreground ml-1 text-xs">whole</span>{/if}
						</td>
						<td class="px-4 py-2 text-right whitespace-nowrap tabular-nums">{duration(run.started_at, run.finished_at)}</td>
						<td class="px-4 py-2 text-right tabular-nums">{rows(run.table_count)}</td>
						<td class="px-4 py-2 text-right tabular-nums" data-rows>{rows(run.row_count)}</td>
						<td class="px-4 py-2 text-right tabular-nums">{rows(run.asset_count)}</td>
						<td class="px-4 py-2 whitespace-nowrap">
							{#if run.flow_run_id}
								<a href="/admin/runs/{run.flow_run_id}" class="text-xs underline-offset-2 hover:underline">Log</a>
							{:else}
								<span class="text-muted-foreground text-xs">by hand</span>
							{/if}
						</td>
					</tr>
					{#if shown}
						<tr class="bg-muted/40 border-b last:border-0" data-lines={run.id}>
							<td colspan="7" class="px-4 py-3">
								{#if run.error}
									<p class="text-destructive mb-2 text-sm break-words" role="alert">{run.error}</p>
								{/if}
								{#if run.target}<p class="text-muted-foreground mb-2 text-xs break-all">To {run.target}</p>{/if}
								{#if !run.tables.length}
									<p class="text-muted-foreground text-sm">It copied no tables.</p>
								{:else}
									<table class="w-full max-w-3xl text-sm">
										<thead class="text-muted-foreground text-left text-xs">
											<tr>
												<th class="py-1 pr-3 font-normal">Table</th>
												<th class="py-1 pr-3 text-right font-normal">Rows</th>
												<th class="py-1 font-normal">Read</th>
											</tr>
										</thead>
										<tbody>
											{#each [...lines.copied, ...(unchangedShown[run.id] ? lines.unchanged : [])] as line (line.table)}
												<tr class="border-t" data-line={line.table}>
													<td class="py-1 pr-3 font-mono text-xs break-all">{line.table}</td>
													<td class="py-1 pr-3 text-right tabular-nums {line.rows ? '' : 'text-muted-foreground'}">{rows(line.rows)}</td>
													<td class="text-muted-foreground py-1 text-xs">{readHow(line)}</td>
												</tr>
											{/each}
										</tbody>
									</table>
									{#if lines.unchanged.length}
										<button
											type="button"
											class="text-muted-foreground mt-2 text-xs underline-offset-2 hover:underline"
											onclick={() => (unchangedShown[run.id] = !unchangedShown[run.id])}
										>
											{unchangedShown[run.id] ? 'Hide' : 'Show'}
											{lines.unchanged.length} table{lines.unchanged.length === 1 ? '' : 's'} with no new rows
										</button>
									{/if}
								{/if}
							</td>
						</tr>
					{/if}
				{/each}
			</tbody>
		</table>
	</div>
{/if}
