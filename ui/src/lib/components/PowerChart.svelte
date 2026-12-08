<script lang="ts">
	// Power drawn over time: one series, from zero, with a crosshair that
	// snaps to the nearest point and reads out its time, watts and note
	// (e.g. how many servers it sums). One series: the heading names it,
	// no legend.
	import { when } from '$lib/format';
	import { watts } from '$lib/power';

	let { points, label }: { points: { at: string; watts: number; note?: string }[]; label: string } = $props();

	/** A round step: 1, 2, 2.5 or 5 times a power of ten. */
	function niceStep(raw: number): number {
		const magnitude = 10 ** Math.floor(Math.log10(Math.max(raw, 1)));
		return [1, 2, 2.5, 5, 10].find((m) => m * magnitude >= raw)! * magnitude;
	}

	const W = 720;
	const H = 220;
	const PAD = { top: 12, right: 12, bottom: 24, left: 56 };

	const xy = $derived(points.map((p) => ({ x: Date.parse(p.at), y: p.watts, p })));
	const x0 = $derived(Math.min(...xy.map((p) => p.x)));
	const x1 = $derived(Math.max(...xy.map((p) => p.x)));
	const top = $derived(Math.max(1, ...xy.map((p) => p.y)));
	const yStep = $derived(niceStep(top / 4));
	const yMax = $derived(Math.ceil((top * 1.05) / yStep) * yStep);

	const sx = (x: number) => PAD.left + ((x - x0) / Math.max(1, x1 - x0)) * (W - PAD.left - PAD.right);
	const sy = (y: number) => PAD.top + (1 - y / yMax) * (H - PAD.top - PAD.bottom);
	const line = $derived(xy.map((p, i) => `${i ? 'L' : 'M'}${sx(p.x).toFixed(1)},${sy(p.y).toFixed(1)}`).join(''));

	const ticks = $derived(Array.from({ length: Math.round(yMax / yStep) + 1 }, (_, i) => i * yStep));
	const sameDay = $derived(x1 - x0 <= 2 * 86_400_000);
	const timeFormat = $derived(
		new Intl.DateTimeFormat(undefined, sameDay ? { hour: '2-digit', minute: '2-digit' } : { month: 'short', day: 'numeric' })
	);
	const xTicks = $derived(xy.length < 2 ? [] : Array.from({ length: 5 }, (_, i) => x0 + ((x1 - x0) * i) / 4));

	let hover = $state<number | null>(null);
	function move(event: PointerEvent) {
		const svg = event.currentTarget as SVGSVGElement;
		const box = svg.getBoundingClientRect();
		const x = ((event.clientX - box.left) / box.width) * W;
		let best = 0;
		for (let i = 1; i < xy.length; i++) if (Math.abs(sx(xy[i].x) - x) < Math.abs(sx(xy[best].x) - x)) best = i;
		hover = xy.length ? best : null;
	}
	const at = $derived(hover === null ? null : xy[hover]);
</script>

{#if xy.length < 2}
	<p class="text-muted-foreground py-8 text-center text-sm">Not enough readings yet for a chart.</p>
{:else}
	<div class="relative">
		<svg
			viewBox="0 0 {W} {H}"
			class="w-full touch-none select-none"
			role="img"
			aria-label={label}
			onpointermove={move}
			onpointerleave={() => (hover = null)}
		>
			{#each ticks as t (t)}
				<line x1={PAD.left} x2={W - PAD.right} y1={sy(t)} y2={sy(t)} class="stroke-border" stroke-width="1" />
				<text x={PAD.left - 6} y={sy(t) + 4} text-anchor="end" class="fill-muted-foreground text-[10px]">{watts(t)}</text>
			{/each}
			{#each xTicks as d, i (i)}
				<text
					x={sx(d)}
					y={H - 6}
					text-anchor={i === 0 ? 'start' : i === xTicks.length - 1 ? 'end' : 'middle'}
					class="fill-muted-foreground text-[10px]">{timeFormat.format(d)}</text
				>
			{/each}
			<path d="{line}L{sx(x1)},{sy(0)}L{sx(x0)},{sy(0)}Z" style="fill: var(--chart-area)" />
			<path d={line} fill="none" stroke-width="2" stroke-linejoin="round" style="stroke: var(--chart-line)" />
			{#if at}
				<line x1={sx(at.x)} x2={sx(at.x)} y1={PAD.top} y2={H - PAD.bottom} class="stroke-muted-foreground" stroke-width="1" />
				<circle cx={sx(at.x)} cy={sy(at.y)} r="4" class="stroke-card" stroke-width="2" style="fill: var(--chart-line)" />
			{/if}
		</svg>
		{#if at}
			<div
				class="bg-card text-card-foreground pointer-events-none absolute top-2 rounded-md border px-2 py-1 text-xs shadow-sm"
				style="left: clamp(0px, calc({(sx(at.x) / W) * 100}% - 70px), calc(100% - 150px))"
				data-readout
			>
				<div class="text-muted-foreground">{when(at.p.at)}</div>
				<div><strong class="tabular-nums">{watts(at.y)}</strong></div>
				{#if at.p.note}<div class="text-muted-foreground">{at.p.note}</div>{/if}
			</div>
		{/if}
	</div>
{/if}
