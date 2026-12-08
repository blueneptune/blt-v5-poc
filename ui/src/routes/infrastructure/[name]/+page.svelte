<script lang="ts">
	import { KeyRound, TriangleAlert } from '@lucide/svelte';
	import { bytes, ago, when } from '$lib/format';
	import PowerChart from '$lib/components/PowerChart.svelte';
	import {
		ENCLOSURE_KINDS,
		KINDS,
		checkProblem,
		driveNote,
		healthText,
		reading,
		reportOf,
		statusLabel,
		statusTone
	} from '$lib/infrastructure';
	import { drawHistory, share, watts } from '$lib/power';

	let { data } = $props();
	const server = $derived(data.server);
	const report = $derived(reportOf(server));
	const tone = $derived(statusTone(server.status));
	const unread = $derived(checkProblem(server));
	const draws = $derived(drawHistory(server.checks));
	const power = $derived(report?.power ?? null);
	const enclosures = $derived(report?.enclosures ?? []);

	const facts = $derived(
		[
			['Model', server.model],
			['Service tag', server.service_tag],
			['Serial', server.serial_number],
			['Host name', server.host_name],
			['Location', server.location],
			['Power', server.power_state],
			['iDRAC', [server.generation, server.firmware].filter(Boolean).join(' ')],
			['BIOS', report?.identity.bios_version],
			['Address', server.address],
			['Certificate', server.trust === 'pinned' ? 'approved (pinned)' : server.trust === 'ca' ? 'by CA' : 'not trusted yet']
		].filter(([, v]) => v) as [string, string][]
	);
</script>

<svelte:head><title>{server.name} · Infrastructure · blt</title></svelte:head>

<a href="/infrastructure" class="text-muted-foreground text-sm hover:underline">← Infrastructure</a>
<div class="mt-2 flex flex-wrap items-baseline gap-3">
	<h1 class="text-2xl font-semibold tracking-tight">{server.name}</h1>
	<span class="rounded-full px-2 py-0.5 text-xs font-medium {tone.chip}">{statusLabel(server.status)}</span>
	<span class="text-muted-foreground text-sm">
		{server.checked_at ? `checked ${ago(server.checked_at)}` : 'not checked yet'}
		{#if report && server.check_state !== 'ok'}· last read {when(report.read_at)}{/if}
	</span>
</div>

{#if unread}
	<p class="mt-3 rounded-xl border p-3 text-sm {tone.card} {tone.text}" role="status">
		{unread}
		{#if server.error && server.check_state !== 'error'}<span class="text-muted-foreground block text-xs">{server.error}</span>{/if}
	</p>
{/if}
{#if server.default_credentials}
	<p class="mt-3 flex items-start gap-2 rounded-xl border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-200">
		<KeyRound class="mt-0.5 size-4 shrink-0" />
		This iDRAC is signed in to with Dell's factory credentials. Give it a password of its own, then change it in
		Administration → Infrastructure.
	</p>
{/if}

<dl class="mt-6 grid max-w-3xl grid-cols-[auto_1fr] gap-x-6 gap-y-1 text-sm">
	{#each facts as [label, value] (label)}
		<dt class="text-muted-foreground">{label}</dt>
		<dd class="break-all">{value}</dd>
	{/each}
</dl>

{#if server.problems.length}
	<h2 class="mt-8 text-lg font-semibold">Problems</h2>
	<ul class="mt-2 space-y-1 text-sm">
		{#each server.problems as problem, i (i)}
			<li class="flex items-start gap-2 {problem.severity === 'Critical' ? 'text-red-800 dark:text-red-300' : 'text-amber-800 dark:text-amber-300'}">
				<TriangleAlert class="mt-0.5 size-4 shrink-0" />
				<span><span class="font-medium">{problem.severity}</span> · {problem.area}: {problem.text}</span>
			</li>
		{/each}
	</ul>
{/if}

{#if report}
	{#if report.subsystems.length}
		<h2 class="mt-8 text-lg font-semibold">Health by part</h2>
		<div class="mt-2 flex flex-wrap gap-2 text-xs">
			{#each report.subsystems as part (part.name)}
				<span class="bg-card rounded-md border px-2 py-1">
					{part.name}: <span class="font-medium {healthText(part.health)}">{part.health ?? '—'}</span>
				</span>
			{/each}
		</div>
	{/if}

	<h2 class="mt-8 text-lg font-semibold">Storage</h2>
	{#each report.controllers as controller (controller.id)}
		<div class="bg-card mt-3 rounded-xl border p-4">
			<div class="flex flex-wrap items-baseline justify-between gap-2">
				<h3 class="font-medium">{controller.name}</h3>
				<span class="text-xs">
					<span class="font-medium {healthText(controller.health)}">{controller.health ?? '—'}</span>
					{#if controller.firmware_version}<span class="text-muted-foreground"> · firmware {controller.firmware_version}</span>{/if}
				</span>
			</div>
			{#if controller.volumes.length}
				<table class="mt-3 w-full text-sm">
					<caption class="text-muted-foreground text-left text-xs">Virtual disks</caption>
					<tbody>
						{#each controller.volumes as volume (volume.id)}
							<tr class="border-t">
								<td class="py-1 pr-3">{volume.name}</td>
								<td class="text-muted-foreground py-1 pr-3">{volume.raid_type ?? ''}</td>
								<td class="py-1 pr-3 tabular-nums">{bytes(volume.capacity_bytes)}</td>
								<td class="py-1 pr-3">{volume.raid_status ?? ''}</td>
								<td class="py-1 text-right font-medium {healthText(volume.health)}">{volume.health ?? '—'}</td>
							</tr>
						{/each}
					</tbody>
				</table>
			{/if}
			{#if controller.drives.length}
				<table class="mt-3 w-full text-sm">
					<caption class="text-muted-foreground text-left text-xs">Drives</caption>
					<tbody>
						{#each controller.drives as drive (drive.id)}
							<tr class="border-t">
								<td class="py-1 pr-3">{drive.name}</td>
								<td class="text-muted-foreground py-1 pr-3">
									{[drive.media_type, drive.protocol, drive.model].filter(Boolean).join(' · ')}
								</td>
								<td class="py-1 pr-3 tabular-nums">{bytes(drive.capacity_bytes)}</td>
								<td class="py-1 pr-3">{driveNote(drive)}</td>
								<td class="py-1 text-right font-medium {healthText(drive.health)}">{drive.health ?? '—'}</td>
							</tr>
						{/each}
					</tbody>
				</table>
			{/if}
		</div>
	{:else}
		<p class="text-muted-foreground mt-2 text-sm">No storage controllers reported.</p>
	{/each}

	{#if enclosures.length}
		<h2 class="mt-8 text-lg font-semibold">Storage enclosures</h2>
		{#each enclosures as enclosure (enclosure.id)}
			<div class="bg-card mt-3 rounded-xl border p-4" data-enclosure={enclosure.id}>
				<div class="flex flex-wrap items-baseline justify-between gap-2">
					<h3 class="font-medium">{[enclosure.model, enclosure.name].filter(Boolean).join(' · ')}</h3>
					<span class="text-xs font-medium {healthText(enclosure.health)}">{enclosure.health ?? '—'}</span>
				</div>
				<p class="text-muted-foreground mt-1 text-xs">
					{[
						enclosure.service_tag && `service tag ${enclosure.service_tag}`,
						enclosure.controller && `on ${enclosure.controller}`,
						enclosure.drive_count !== null && `${enclosure.drive_count} drives (listed under its controller above)`
					]
						.filter(Boolean)
						.join(' · ')}
				</p>
				<div class="mt-3 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
					{#each ENCLOSURE_KINDS as { kind, label } (kind)}
						{@const parts = enclosure.components.filter((c) => c.kind === kind)}
						{#if parts.length}
							<div>
								<h4 class="text-muted-foreground text-xs">{label}</h4>
								<ul class="mt-1 space-y-1 text-sm">
									{#each parts as part (part.name)}
										<li class="flex justify-between gap-2">
											<span>{part.name}</span>
											<span>
												<span class="text-muted-foreground tabular-nums">{reading(part)}</span>
												<span class="ml-2 font-medium {healthText(part.health)}">{part.health ?? '—'}</span>
											</span>
										</li>
									{/each}
								</ul>
							</div>
						{/if}
					{/each}
				</div>
				<p class="text-muted-foreground mt-3 text-xs">
					{#if enclosure.power?.consumed_watts}Drawing {watts(enclosure.power.consumed_watts)}.{:else}Its iDRAC gives no power reading for it.{/if}
				</p>
			</div>
		{/each}
	{/if}

	<h2 class="mt-8 text-lg font-semibold">Power drawn</h2>
	{#if power}
		{@const pct = share(power.consumed_watts, power.capacity_watts)}
		<div class="mt-2 grid gap-4 md:grid-cols-[16rem_1fr]">
			<div class="bg-card rounded-xl border p-4 text-sm">
				<p class="text-muted-foreground text-xs">Now</p>
				<p class="text-3xl font-semibold tabular-nums" data-watts-now>{watts(power.consumed_watts)}</p>
				<p class="text-muted-foreground text-xs">
					{#if pct !== null}{pct}% of the {watts(power.capacity_watts)} a supply can deliver{/if}
				</p>
				{#if power.interval_minutes && power.average_watts !== null}
					<dl class="mt-3 grid grid-cols-[auto_1fr] gap-x-3 text-xs">
						<dt class="text-muted-foreground">Average</dt>
						<dd class="tabular-nums">{watts(power.average_watts)}</dd>
						<dt class="text-muted-foreground">Lowest</dt>
						<dd class="tabular-nums">{watts(power.min_watts)}</dd>
						<dt class="text-muted-foreground">Peak</dt>
						<dd class="tabular-nums">{watts(power.max_watts)}</dd>
					</dl>
					<p class="text-muted-foreground mt-1 text-xs">Over the iDRAC's last {power.interval_minutes} minutes.</p>
				{/if}
				{#if power.supplies.length}
					<ul class="mt-3 space-y-0.5 border-t pt-2 text-xs">
						{#each power.supplies as supply (supply.name)}
							<li class="flex justify-between gap-2">
								<span>{supply.name}</span>
								<span class="tabular-nums">{supply.input_watts === null ? '—' : `${watts(supply.input_watts)} in`}</span>
							</li>
						{/each}
					</ul>
				{/if}
			</div>
			<div class="bg-card rounded-xl border p-4">
				<h3 class="text-sm font-medium">Last day</h3>
				<PowerChart points={draws} label="{server.name}'s power drawn, last day" />
			</div>
		</div>
	{:else}
		<p class="text-muted-foreground mt-2 text-sm">This iDRAC gives no power reading.</p>
	{/if}

	<h2 class="mt-8 text-lg font-semibold">Power and cooling</h2>
	<div class="mt-2 grid gap-4 md:grid-cols-3">
		{#each KINDS as { kind, label } (kind)}
			{@const parts = report.components.filter((c) => c.kind === kind)}
			<div class="bg-card rounded-xl border p-4">
				<h3 class="text-sm font-medium">{label}</h3>
				<ul class="mt-2 space-y-1 text-sm">
					{#each parts as part (part.name)}
						<li class="flex justify-between gap-2">
							<span>{part.name}</span>
							<span>
								<span class="text-muted-foreground tabular-nums">{reading(part)}</span>
								<span class="ml-2 font-medium {healthText(part.health)}">{part.health ?? '—'}</span>
							</span>
						</li>
					{:else}
						<li class="text-muted-foreground">None reported.</li>
					{/each}
				</ul>
			</div>
		{/each}
	</div>

	<h2 class="mt-8 text-lg font-semibold">Active alerts</h2>
	{#if report.active_alerts.length}
		<ul class="mt-2 space-y-1 text-sm">
			{#each report.active_alerts as alert, i (i)}
				<li class={alert.severity === 'Critical' ? 'text-red-800 dark:text-red-300' : 'text-amber-800 dark:text-amber-300'}>
					<span class="font-medium">{alert.severity}</span> · {alert.message}
					<span class="text-muted-foreground text-xs">{alert.message_id ?? ''} {alert.at ? when(alert.at) : ''}</span>
				</li>
			{/each}
		</ul>
	{:else}
		<p class="text-muted-foreground mt-2 text-sm">
			{server.generation === 'iDRAC8' ? 'iDRAC8 does not report active alerts: see the event log below.' : 'None.'}
		</p>
	{/if}

	<h2 class="mt-8 text-lg font-semibold">Event log: warnings and criticals</h2>
	{#if report.log.length}
		<table class="mt-2 w-full text-sm">
			<tbody>
				{#each report.log as entry, i (i)}
					<tr class="border-t">
						<td class="text-muted-foreground py-1 pr-3 whitespace-nowrap">{entry.at ? when(entry.at) : ''}</td>
						<td class="py-1 pr-3 font-medium {healthText(entry.severity)}">{entry.severity}</td>
						<td class="py-1">{entry.message}</td>
					</tr>
				{/each}
			</tbody>
		</table>
	{:else}
		<p class="text-muted-foreground mt-2 text-sm">No warnings or criticals in the event log.</p>
	{/if}

	{#if report.missing.length}
		<p class="text-muted-foreground mt-6 text-xs">This iDRAC did not report: {report.missing.join(', ')}.</p>
	{/if}
{/if}

{#if server.checks.length}
	<h2 class="mt-8 text-lg font-semibold">Recent checks</h2>
	<div class="mt-2 flex flex-wrap gap-0.5" aria-label="Recent checks, oldest first">
		{#each [...server.checks].reverse() as check (check.checked_at)}
			{@const status =
				check.check_state !== 'ok' ? 'attention' : check.health === 'Critical' ? 'critical' : check.health === 'Warning' ? 'warning' : 'ok'}
			<span
				class="inline-block h-5 w-2 rounded-sm {statusTone(status).chip}"
				title="{when(check.checked_at)}: {check.check_state === 'ok' ? (check.health ?? 'read') : check.check_state}"
			></span>
		{/each}
	</div>
{/if}
