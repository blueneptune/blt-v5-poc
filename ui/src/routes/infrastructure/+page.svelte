<script lang="ts">
	import { applyAction, enhance } from '$app/forms';
	import { invalidateAll } from '$app/navigation';
	import type { SubmitFunction } from '@sveltejs/kit';
	import { CircleCheck, CircleHelp, KeyRound, OctagonAlert, RefreshCw, ShieldQuestion, TriangleAlert } from '@lucide/svelte';
	import { Button } from '$lib/components/ui/button';
	import InfrastructureTabs from '$lib/components/InfrastructureTabs.svelte';
	import { watts } from '$lib/power';
	import { ago, when } from '$lib/format';
	import { STATUSES, bannerLines, checkProblem, counts, statusLabel, statusTone, type Status } from '$lib/infrastructure';

	let { data } = $props();
	const tally = $derived(counts(data.servers));
	const banner = $derived(bannerLines(data.servers));

	let only = $state<Status | null>(null);
	const shown = $derived(only ? data.servers.filter((s) => s.status === only) : data.servers);

	type Outcome = { started?: { id: string; name: string }; trusted?: boolean; message?: string };
	let pending = $state<Record<string, boolean>>({});
	let outcomes = $state<Record<string, Outcome>>({});

	/** Runs an action in place; a started check is followed by a reload a
	 * little later, so its result shows without leaving the page. */
	function inPlace(server: string): SubmitFunction {
		return ({ cancel }) => {
			if (pending[server]) return cancel();
			pending[server] = true;
			delete outcomes[server];
			return async ({ result, update }) => {
				pending[server] = false;
				if (result.type === 'success' || result.type === 'failure') {
					outcomes[server] = (result.data ?? {}) as Outcome;
					await update({ reset: false });
					if (result.type === 'success') setTimeout(() => invalidateAll(), 8000);
				} else if (result.type === 'error') {
					outcomes[server] = { message: result.error?.message ?? 'That did not work.' };
				} else await applyAction(result);
			};
		};
	}

	const ICONS = { critical: OctagonAlert, warning: TriangleAlert, attention: ShieldQuestion, pending: CircleHelp, ok: CircleCheck };
</script>

<svelte:head><title>Infrastructure · blt</title></svelte:head>

<InfrastructureTabs current="health" />

<h1 class="text-2xl font-semibold tracking-tight">Infrastructure health</h1>
<p class="text-muted-foreground mt-1 text-sm">
	Servers checked through their iDRACs every 15 minutes: active alerts, storage (controllers, drives, virtual
	disks), power and cooling.
	{#if data.admin}<a href="/admin/infrastructure" class="underline-offset-2 hover:underline">Add or change servers</a>.{/if}
</p>

{#if banner.length}
	<div
		class="mt-4 flex items-start gap-2 rounded-xl border p-3 text-sm {banner.some((l) => l.tone === 'critical')
			? 'border-red-300 bg-red-50 text-red-900 dark:border-red-900 dark:bg-red-950/40 dark:text-red-200'
			: 'border-amber-300 bg-amber-50 text-amber-900 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-200'}"
		role="alert"
	>
		<TriangleAlert class="mt-0.5 size-4 shrink-0" />
		<ul class="space-y-1">
			{#each banner as line, i (i)}
				<li>
					<a href="#server-{line.name}" class="underline-offset-2 hover:underline">{line.text}</a>
				</li>
			{/each}
		</ul>
	</div>
{/if}

{#if data.servers.length}
	<div class="mt-4 flex flex-wrap gap-2" role="group" aria-label="Show only">
		{#each STATUSES as { status, label } (status)}
			{@const Icon = ICONS[status]}
			{#if tally[status]}
				<button
					type="button"
					class="inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-medium {statusTone(status).chip} {only ===
					status
						? 'ring-foreground/40 ring-2'
						: ''}"
					aria-pressed={only === status}
					onclick={() => (only = only === status ? null : status)}
				>
					<Icon class="size-3.5" />
					{tally[status]} {label}
				</button>
			{/if}
		{/each}
		{#if only}
			<button type="button" class="text-muted-foreground text-xs underline-offset-2 hover:underline" onclick={() => (only = null)}
				>Show all {data.servers.length}</button
			>
		{/if}
	</div>
{/if}

<div class="mt-4 grid gap-4 md:grid-cols-2 xl:grid-cols-3">
	{#each shown as server (server.name)}
		{@const tone = statusTone(server.status)}
		{@const Icon = ICONS[server.status]}
		{@const outcome = outcomes[server.name]}
		{@const unread = checkProblem(server)}
		<div id="server-{server.name}" class="flex flex-col rounded-xl border hover:shadow-sm {tone.card}" data-status={server.status}>
			<a href="/infrastructure/{server.name}" class="block flex-1 rounded-xl p-4">
				<div class="flex items-baseline justify-between gap-2">
					<h2 class="font-medium">{server.name}</h2>
					<span class="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium {tone.chip}">
						<Icon class="size-3.5" />
						{statusLabel(server.status)}
					</span>
				</div>
				<p class="text-muted-foreground mt-1 text-xs">
					{[server.model, server.service_tag, server.generation].filter(Boolean).join(' · ') || server.address}
				</p>

				{#if server.problems.length}
					<ul class="mt-3 space-y-1 text-xs">
						{#each server.problems.slice(0, 3) as problem, i (i)}
							<li class="flex items-start gap-1 {problem.severity === 'Critical' ? 'text-red-800 dark:text-red-300' : 'text-amber-800 dark:text-amber-300'}">
								<TriangleAlert class="mt-px size-3.5 shrink-0" />
								<span><span class="font-medium">{problem.area}</span>: {problem.text}</span>
							</li>
						{/each}
						{#if server.problems.length > 3}
							<li class="text-muted-foreground">and {server.problems.length - 3} more…</li>
						{/if}
					</ul>
				{:else if server.status === 'ok'}
					<p class="mt-3 text-xs {tone.text}">No alerts; storage, power and cooling OK.</p>
				{/if}

				{#if unread}
					<p class="mt-2 text-xs {tone.text}">{unread}</p>
				{/if}

				{#if server.default_credentials}
					<p
						class="mt-2 flex items-start gap-1 rounded-md bg-amber-100 px-2 py-1 text-xs text-amber-900 dark:bg-amber-950 dark:text-amber-200"
						data-default-credentials
					>
						<KeyRound class="mt-px size-3.5 shrink-0" />
						Uses Dell's factory credentials: change its iDRAC password, then update it in blt.
					</p>
				{/if}

				<p class="text-muted-foreground mt-3 text-xs">
					{#if server.power_watts !== null && server.check_state === 'ok'}<span data-watts>{watts(server.power_watts)}</span> ·{/if}
					{#if server.enclosure_count}{server.enclosure_count} enclosure{server.enclosure_count === 1 ? '' : 's'} ·{/if}
					Storage {server.storage_health ?? '—'} ·
					{server.checked_at ? `checked ${ago(server.checked_at)}` : 'not checked yet'}
					{#if server.last_read_at && server.check_state !== 'ok'}· last read {when(server.last_read_at)}{/if}
				</p>
			</a>

			{#if data.admin && server.presented}
				<form method="POST" action="?/trust" use:enhance={inPlace(server.name)} class="border-t px-4 py-3 text-xs">
					<input type="hidden" name="name" value={server.name} />
					<input type="hidden" name="sha256" value={server.presented.sha256} />
					<p class="font-medium">Certificate to approve: {server.presented.subject}</p>
					<p class="text-muted-foreground mt-1 font-mono break-all">SHA-256 {server.presented.sha256}</p>
					<p class="text-muted-foreground mt-1">
						Compare it with the iDRAC's own (iDRAC Settings → Services → Web Server → SSL certificate) before
						trusting it.
						{#if server.presented.not_after}Expires {when(server.presented.not_after)}.{/if}
					</p>
					<Button type="submit" size="sm" class="mt-2" disabled={pending[server.name]}>The fingerprint matches: trust it</Button>
				</form>
			{/if}

			{#if data.admin}
				<form method="POST" action="?/check" use:enhance={inPlace(server.name)} class="flex items-center gap-2 border-t px-4 py-2 text-xs">
					<input type="hidden" name="name" value={server.name} />
					<button
						type="submit"
						class="text-muted-foreground hover:text-foreground inline-flex items-center gap-1 font-medium"
						disabled={pending[server.name]}
					>
						<RefreshCw class="size-3.5 {pending[server.name] ? 'animate-spin' : ''}" /> Check now
					</button>
					<span aria-live="polite" class="empty:hidden">
						{#if outcome?.message}
							<span class="text-destructive" role="alert">{outcome.message}</span>
						{:else if outcome?.started}
							<span class="text-emerald-700 dark:text-emerald-300" data-run-started>
								{outcome.trusted ? 'Trusted; checking' : 'Checking'}:
								<a href="/admin/runs/{outcome.started.id}" class="font-medium underline-offset-2 hover:underline">{outcome.started.name}</a>
							</span>
						{/if}
					</span>
				</form>
			{/if}
		</div>
	{:else}
		<p class="text-muted-foreground text-sm">
			No servers yet.
			{#if data.admin}<a href="/admin/infrastructure" class="underline-offset-2 hover:underline">Add one</a>.{/if}
		</p>
	{/each}
</div>
