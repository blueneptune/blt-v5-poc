<script lang="ts">
	import { product as productOf, type Product } from '$lib/products';

	/** A product's colour dot and name: by key (a source's type) or as found. */
	let { product, key, compact = false }: { product?: Product; key?: string; compact?: boolean } = $props();
	const shown = $derived(product ?? productOf(key));
</script>

<span class="inline-flex items-center gap-1.5 text-xs whitespace-nowrap" data-product={shown.key}>
	<span class="size-2 shrink-0 rounded-full" style="background-color: {shown.color}" aria-hidden="true"></span>
	{#if !compact}<span class="text-muted-foreground">{shown.label}</span>{/if}
</span>
