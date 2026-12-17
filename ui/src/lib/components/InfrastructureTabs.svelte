<script lang="ts">
	// Infrastructure's two views: each server's health, and power drawn.
	let { current }: { current: 'health' | 'power' } = $props();
	const TABS = [
		{ id: 'health', label: 'Health', href: '/infrastructure' },
		{ id: 'power', label: 'Power', href: '/infrastructure/power' }
	] as const;
</script>

<nav class="mb-4 flex gap-1 border-b text-sm" aria-label="Infrastructure">
	{#each TABS as tab (tab.id)}
		<a
			href={tab.href}
			aria-current={current === tab.id ? 'page' : undefined}
			class="-mb-px border-b-2 px-3 py-1.5 {current === tab.id
				? 'border-foreground font-medium'
				: 'text-muted-foreground hover:text-foreground border-transparent'}">{tab.label}</a
		>
	{/each}
</nav>
