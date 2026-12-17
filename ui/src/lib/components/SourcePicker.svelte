<script lang="ts">
	/**
	 * A run-now parameter that names sources: a drop-down of the
	 * product's sources, with check boxes for a list parameter and one
	 * choice for a single-source one. Each checked source posts as
	 * `param:<name>`, which parameterValues (lib/admin.ts) reads back;
	 * nothing checked leaves it to the deployment.
	 */
	import { ChevronDown } from '@lucide/svelte';
	import { pickedText } from '$lib/admin';

	let {
		id,
		name,
		title,
		many,
		required = false,
		choices,
		fallback
	}: {
		id: string;
		/** The parameter. */
		name: string;
		title: string;
		many: boolean;
		required?: boolean;
		/** The product's sources, by name. */
		choices: string[];
		/** What nothing chosen means, e.g. "every CommCell". */
		fallback: string;
	} = $props();

	let picked = $state<string[]>([]);
	let one = $state('');
	const chosen = $derived(many ? picked : one ? [one] : []);
</script>

<details class="group bg-background mt-1 rounded-md border text-sm">
	<summary
		id="{id}-summary"
		class="flex h-8 cursor-pointer list-none items-center justify-between gap-2 px-2 select-none [&::-webkit-details-marker]:hidden"
		aria-label="{title}: {pickedText(chosen, fallback)}"
	>
		<span class="truncate {chosen.length ? '' : 'text-muted-foreground'}">{pickedText(chosen, fallback)}</span>
		<ChevronDown class="text-muted-foreground size-4 shrink-0 transition-transform group-open:rotate-180" />
	</summary>
	<fieldset class="max-h-56 overflow-y-auto border-t px-2 py-1" aria-labelledby="{id}-summary">
		<legend class="sr-only">{title}</legend>
		{#if !many && !required}
			<label class="flex min-h-8 items-center gap-2">
				<input type="radio" name="param:{name}" value="" bind:group={one} />
				<span class="text-muted-foreground">{fallback}</span>
			</label>
		{/if}
		{#each choices as choice (choice)}
			<label class="flex min-h-8 items-center gap-2">
				{#if many}
					<input type="checkbox" name="param:{name}" value={choice} bind:group={picked} />
				{:else}
					<input type="radio" name="param:{name}" value={choice} bind:group={one} />
				{/if}
				<span class="break-all">{choice}</span>
			</label>
		{/each}
	</fieldset>
</details>
