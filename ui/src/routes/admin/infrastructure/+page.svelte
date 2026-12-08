<script lang="ts">
	import { enhance } from '$app/forms';
	import { Button } from '$lib/components/ui/button';
	import CollectorSelect from '$lib/components/CollectorSelect.svelte';
	import { when } from '$lib/format';

	let { data, form } = $props();

	// Which row's "change password" form is open, and which removal is
	// waiting for its second click.
	let editing = $state<string | null>(null);
	let removing = $state<string | null>(null);

	const input = 'bg-background mt-1 h-9 w-full rounded-md border px-3 text-sm';
	const trustWords = { pinned: 'approved certificate', ca: 'CA', none: 'not trusted yet' } as const;
</script>

<svelte:head><title>Infrastructure · Administration · blt</title></svelte:head>

<h1 class="text-2xl font-semibold tracking-tight">Infrastructure</h1>
<p class="text-muted-foreground mt-1 max-w-2xl text-sm">
	The servers blt checks through their iDRACs (8, 9 and 10, over Redfish), each with its own iDRAC user - a
	read-only one is enough. Passwords are kept in Prefect and never shown again. Health shows on the
	<a href="/infrastructure" class="underline-offset-2 hover:underline">Infrastructure page</a>.
</p>

{#if data.unavailable}
	<p class="text-destructive mt-4 text-sm" role="alert">{data.unavailable}</p>
{/if}

{#if data.servers.length}
	<table class="mt-6 w-full max-w-5xl text-sm">
		<thead class="text-muted-foreground text-left text-xs">
			<tr>
				<th class="py-1 pr-3 font-normal">Name</th>
				<th class="py-1 pr-3 font-normal">iDRAC</th>
				<th class="py-1 pr-3 font-normal">User</th>
				<th class="py-1 pr-3 font-normal">Certificate</th>
				<th class="py-1 pr-3 font-normal">Checked by</th>
				<th class="py-1 font-normal"></th>
			</tr>
		</thead>
		<tbody>
			{#each data.servers as server (server.name)}
				<tr class="border-t align-top" data-server={server.name}>
					<td class="py-2 pr-3">
						<a href="/infrastructure/{server.name}" class="font-medium underline-offset-2 hover:underline">{server.name}</a>
						{#if !server.collect}<span class="text-muted-foreground block text-xs">not checked on schedule</span>{/if}
					</td>
					<td class="py-2 pr-3 break-words">{server.address.replace(/^https:\/\//, '')}</td>
					<td class="py-2 pr-3">{server.username ?? '—'}</td>
					<td class="py-2 pr-3">
						{trustWords[server.trust]}
						{#if server.pinned_sha256}
							<span class="text-muted-foreground block font-mono text-[10px]" title="SHA-256 {server.pinned_sha256}"
								>{server.pinned_sha256.slice(0, 23)}…</span
							>
						{/if}
					</td>
					<td class="py-2 pr-3">{server.collector ?? 'blt'}</td>
					<td class="py-2 text-right whitespace-nowrap">
						<Button size="sm" variant="outline" onclick={() => (editing = editing === server.name ? null : server.name)}>Change</Button>
						<form method="POST" action="?/change" use:enhance class="inline">
							<input type="hidden" name="name" value={server.name} />
							<input type="hidden" name="collect" value={server.collect ? 'false' : 'true'} />
							<Button type="submit" size="sm" variant="outline">{server.collect ? 'Pause' : 'Resume'}</Button>
						</form>
						<form
							method="POST"
							action="?/remove"
							use:enhance={({ cancel }) => {
								if (removing !== server.name) {
									removing = server.name;
									return cancel();
								}
								removing = null;
							}}
							class="inline"
						>
							<input type="hidden" name="name" value={server.name} />
							<Button type="submit" size="sm" variant={removing === server.name ? 'destructive' : 'outline'}>
								{removing === server.name ? 'Remove it and its history' : 'Remove'}
							</Button>
						</form>
					</td>
				</tr>
				{#if editing === server.name}
					<tr>
						<td colspan="6" class="pb-4">
							<form method="POST" action="?/change" use:enhance class="bg-card grid gap-3 rounded-xl border p-4 md:grid-cols-3">
								<input type="hidden" name="name" value={server.name} />
								<div>
									<label class="text-xs font-medium" for="u-{server.name}">User</label>
									<input id="u-{server.name}" name="username" placeholder={server.username ?? ''} class={input} />
								</div>
								<div>
									<label class="text-xs font-medium" for="p-{server.name}">New password</label>
									<input id="p-{server.name}" name="password" type="password" autocomplete="new-password" class={input} />
								</div>
								<div>
									<label class="text-xs font-medium" for="a-{server.name}">Address</label>
									<input id="a-{server.name}" name="address" placeholder={server.address} class={input} />
								</div>
								<label class="flex items-center gap-2 text-xs md:col-span-2">
									<input type="checkbox" name="clear_pin" value="true" disabled={server.trust !== 'pinned'} />
									Forget the approved certificate (its next check offers the one it presents for approval)
								</label>
								<div class="text-right"><Button type="submit" size="sm">Save and check</Button></div>
								<p class="text-muted-foreground text-xs md:col-span-3">Only what you fill in changes. Last changed {when(server.updated)}.</p>
							</form>
						</td>
					</tr>
				{/if}
				{#if form?.name === server.name && (form?.message || form?.changed)}
					<tr>
						<td colspan="6" class="pb-2 text-xs" aria-live="polite">
							{#if form.message}<span class="text-destructive" role="alert">{form.message}</span>
							{:else}<span class="text-emerald-700 dark:text-emerald-300">Saved; checking it now.</span>{/if}
						</td>
					</tr>
				{/if}
			{/each}
		</tbody>
	</table>
{:else if !data.unavailable}
	<p class="text-muted-foreground mt-6 text-sm">No servers yet.</p>
{/if}

<h2 class="mt-10 text-lg font-semibold">Add a server</h2>
<form method="POST" action="?/add" use:enhance class="mt-3 grid max-w-2xl gap-5">
	<div class="grid gap-5 md:grid-cols-2">
		<div>
			<label class="text-sm font-medium" for="name">Name in blt</label>
			<input id="name" name="name" required pattern="[a-z0-9][a-z0-9\-]*" placeholder="r750-db01" class={input} />
			<p class="text-muted-foreground mt-1 text-xs">Lower case letters, digits and dashes.</p>
		</div>
		<div>
			<label class="text-sm font-medium" for="address">iDRAC address</label>
			<input id="address" name="address" required placeholder="idrac-r750-db01.example.com" class={input} />
			<p class="text-muted-foreground mt-1 text-xs">Host name or IP; https://host:port for another port.</p>
		</div>
		<div>
			<label class="text-sm font-medium" for="username">iDRAC user</label>
			<input id="username" name="username" required autocomplete="off" class={input} />
		</div>
		<div>
			<label class="text-sm font-medium" for="password">Password</label>
			<input id="password" name="password" type="password" required autocomplete="new-password" class={input} />
		</div>
	</div>

	{#if data.collectors.some((c) => !c.own)}
		<div>
			<label class="text-sm font-medium" for="collector">Checked by</label>
			<div class="mt-1"><CollectorSelect id="collector" collectors={data.collectors} /></div>
			<p class="text-muted-foreground mt-1 text-xs">The collector that can reach the iDRAC.</p>
		</div>
	{/if}

	<details>
		<summary class="cursor-pointer text-sm font-medium">Its certificate is issued by a company CA</summary>
		<label class="sr-only" for="ca_certificate">CA certificate</label>
		<textarea
			id="ca_certificate"
			name="ca_certificate"
			rows="5"
			placeholder="-----BEGIN CERTIFICATE-----"
			class="bg-background mt-2 w-full rounded-md border px-3 py-2 font-mono text-xs"
		></textarea>
		<p class="text-muted-foreground mt-1 text-xs">
			Leave empty for Dell's own (self-signed) certificate: the first check fetches it - without signing in - and
			you approve its fingerprint on the Infrastructure page.
		</p>
	</details>

	{#if form?.action === 'add'}
		<p class="text-sm" aria-live="polite">
			{#if form.message}<span class="text-destructive" role="alert">{form.message}</span>
			{:else if form.added}
				<span class="text-emerald-700 dark:text-emerald-300">
					{form.name} added{form.run ? ' and being checked' : ''}. See it on the
					<a href="/infrastructure#server-{form.name}" class="font-medium underline-offset-2 hover:underline">Infrastructure page</a>.
				</span>
			{/if}
		</p>
	{/if}

	<div><Button type="submit">Add and check</Button></div>
</form>
