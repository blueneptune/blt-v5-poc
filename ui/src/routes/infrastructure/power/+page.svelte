<script lang="ts">
	import InfrastructureTabs from '$lib/components/InfrastructureTabs.svelte';
	import PowerChart from '$lib/components/PowerChart.svelte';
	import { WINDOWS, energy, rackLabel, share, watts } from '$lib/power';

	let { data } = $props();
	const power = $derived(data.power);
	const span = $derived(WINDOWS.find((w) => w.hours === data.hours) ?? WINDOWS[0]);
	const byName = $derived(new Map(power.servers.map((s) => [s.name, s])));
	// Bars in every rack share one scale: the highest draw now.
	const most = $derived(Math.max(1, ...power.servers.filter((s) => s.current).map((s) => s.watts ?? 0)));
	const series = $derived(
		power.series.map((p) => ({ at: p.at, watts: p.watts, note: `${p.servers} server${p.servers === 1 ? '' : 's'}` }))
	);
	const used = $derived(share(power.total_watts, power.capacity_watts));
</script>

<svelte:head><title>Power · Infrastructure · blt</title></svelte:head>

<InfrastructureTabs current="power" />

<div class="flex flex-wrap items-end justify-between gap-3">
	<div>
		<h1 class="text-2xl font-semibold tracking-tight">Power</h1>
		<p class="text-muted-foreground mt-1 max-w-2xl text-sm">
			What each server draws, as its iDRAC reads it at every check. Storage enclosures such as an MD1400 are not
			counted: their iDRAC view has no reading.
		</p>
	</div>
	<div class="flex gap-1 text-xs" role="group" aria-label="Window">
		{#each WINDOWS as w (w.hours)}
			<a
				href="?hours={w.hours}"
				aria-current={w.hours === data.hours ? 'true' : undefined}
				class="rounded-full border px-3 py-1 {w.hours === data.hours ? 'bg-foreground text-background' : 'hover:bg-muted'}"
				>{w.label}</a
			>
		{/each}
	</div>
</div>

<div class="mt-4 grid gap-4 sm:grid-cols-3">
	<div class="bg-card rounded-xl border p-4" data-tile="now">
		<p class="text-muted-foreground text-xs">Drawing now</p>
		<p class="mt-1 text-3xl font-semibold tabular-nums">{watts(power.total_watts)}</p>
		<p class="text-muted-foreground mt-1 text-xs">
			{#if used !== null}{used}% of the {watts(power.capacity_watts)} their supplies can deliver{:else}No capacity reported{/if}
		</p>
	</div>
	<div class="bg-card rounded-xl border p-4" data-tile="energy">
		<p class="text-muted-foreground text-xs">Energy, last {span.label}</p>
		<p class="mt-1 text-3xl font-semibold tabular-nums">{energy(power.energy_kwh)}</p>
		<p class="text-muted-foreground mt-1 text-xs">From the checks that read each server.</p>
	</div>
	<div class="bg-card rounded-xl border p-4" data-tile="servers">
		<p class="text-muted-foreground text-xs">Servers counted</p>
		<p class="mt-1 text-3xl font-semibold tabular-nums">
			{power.servers_reporting}{' '}<span class="text-muted-foreground text-base font-normal">of {power.servers.length}</span>
		</p>
		<p class="text-muted-foreground mt-1 text-xs">
			{#if power.servers_without}{power.servers_without} with no reading in the last hour.{:else}All read in the last hour.{/if}
		</p>
	</div>
</div>

<section class="bg-card mt-4 rounded-xl border p-4">
	<h2 class="font-medium">All servers, last {span.label}</h2>
	<p class="text-muted-foreground text-xs">
		The sum of each server's draw, every {power.step_minutes < 60 ? `${power.step_minutes} minutes` : power.step_minutes === 60 ? 'hour' : `${power.step_minutes / 60} hours`}. A dip can be a server not read: the readout says how many were.
	</p>
	<div class="mt-3"><PowerChart points={series} label="All servers' power drawn, last {span.label}" /></div>
</section>

<section class="mt-6">
	<h2 class="text-lg font-semibold">By rack, now</h2>
	<p class="text-muted-foreground text-xs">
		Top of the rack first. Where a server is comes from its iDRAC (Server Topology, or the chassis location).
	</p>
	{#if power.racks.length}
		<div class="mt-3 grid gap-4 md:grid-cols-2 xl:grid-cols-3">
			{#each power.racks as rack (rackLabel(rack))}
				<div class="bg-card rounded-xl border p-4" data-rack={rack.rack ?? 'none'}>
					<div class="flex items-baseline justify-between gap-2">
						<h3 class="font-medium">{rackLabel(rack)}</h3>
						<span class="text-sm font-semibold tabular-nums">{watts(rack.watts)}</span>
					</div>
					<ul class="mt-3 space-y-2">
						{#each rack.servers as name (name)}
							{@const s = byName.get(name)}
							<li class="grid grid-cols-[2.5rem_1fr_4rem] items-center gap-2 text-xs">
								<span class="text-muted-foreground tabular-nums">{s?.rack_unit ? `U${s.rack_unit}` : ''}</span>
								<span class="min-w-0">
									<a href="/infrastructure/{name}" class="block truncate underline-offset-2 hover:underline">{name}</a>
									<span class="bg-muted mt-1 block h-1.5 rounded-full">
										<span
											class="block h-1.5 rounded-full"
											style="width: {((s?.watts ?? 0) / most) * 100}%; background: var(--chart-line)"
										></span>
									</span>
								</span>
								<span class="text-right font-medium tabular-nums">{watts(s?.watts)}</span>
							</li>
						{/each}
					</ul>
				</div>
			{/each}
		</div>
	{:else}
		<p class="text-muted-foreground mt-3 text-sm">No server has a reading in the last hour.</p>
	{/if}
</section>

<section class="mt-6">
	<h2 class="text-lg font-semibold">Each server</h2>
	<div class="mt-3 overflow-x-auto">
		<table class="w-full min-w-[42rem] text-sm">
			<thead class="text-muted-foreground text-left text-xs">
				<tr>
					<th class="py-1 pr-3 font-normal">Server</th>
					<th class="py-1 pr-3 font-normal">Where</th>
					<th class="py-1 pr-3 text-right font-normal">Now</th>
					<th class="py-1 pr-3 text-right font-normal">Average</th>
					<th class="py-1 pr-3 text-right font-normal">Peak</th>
					<th class="py-1 pr-3 text-right font-normal">Of capacity</th>
					<th class="py-1 text-right font-normal">Energy</th>
				</tr>
			</thead>
			<tbody>
				{#each power.servers as s (s.name)}
					{@const pct = s.current ? share(s.watts, s.capacity_watts) : null}
					<tr class="border-t" data-server={s.name}>
						<td class="py-1.5 pr-3">
							<a href="/infrastructure/{s.name}" class="font-medium underline-offset-2 hover:underline">{s.name}</a>
							{#if s.model}<span class="text-muted-foreground block text-xs">{s.model}</span>{/if}
						</td>
						<td class="text-muted-foreground py-1.5 pr-3 text-xs">{s.location ?? '—'}</td>
						<td class="py-1.5 pr-3 text-right tabular-nums">
							{#if s.current}{watts(s.watts)}{:else}<span class="text-muted-foreground text-xs">no reading now</span>{/if}
						</td>
						<td class="py-1.5 pr-3 text-right tabular-nums">{watts(s.average_watts)}</td>
						<td class="py-1.5 pr-3 text-right tabular-nums">{watts(s.peak_watts)}</td>
						<td class="py-1.5 pr-3 text-right tabular-nums">
							{pct === null ? '—' : `${pct}%`}
							{#if s.capacity_watts}<span class="text-muted-foreground block text-xs">of {watts(s.capacity_watts)}</span>{/if}
						</td>
						<td class="py-1.5 text-right tabular-nums">{energy(s.energy_kwh)}</td>
					</tr>
				{/each}
			</tbody>
		</table>
	</div>
</section>
