import { env } from '$env/dynamic/private';
import { fail } from '@sveltejs/kit';
import { reason, refused, requireAdmin } from '$lib/server/admin';
import { must } from '$lib/server/api';
import { allowed } from '$lib/server/auth';
import { runsFor, type SourceRun } from '$lib/sources';
import type { Actions, PageServerLoad } from './$types';

/**
 * A source with no succeeded collection run in this many hours is
 * overdue: BLT_UI_COLLECTION_OVERDUE_HOURS, 12 when unset or not a
 * positive number, and at most the API's 90 days.
 */
function overdueHours(value: string | undefined = env.BLT_UI_COLLECTION_OVERDUE_HOURS): number {
	const hours = Number(value);
	return value && Number.isFinite(hours) && hours > 0 ? Math.min(hours, 24 * 90) : 12;
}

const PRODUCTS = ['commvault', 'rubrik', 'netbackup'];

export const load: PageServerLoad = async ({ locals }) => {
	const week = new Date(Date.now() - 7 * 24 * 3_600_000).toISOString();
	const hours = overdueHours();
	// Only an admin may start runs; for anyone else the cards have no
	// Run control, and Prefect is not asked.
	const admin = allowed(locals.user, 'admin');
	const [sources, summary, deployments, collectors] = await Promise.all([
		locals.api.GET('/v1/sources', { params: { query: { overdue_hours: hours } } }),
		locals.api.GET('/v1/jobs/summary', { params: { query: { group: ['source'], since: week } } }),
		admin ? locals.api.GET('/v1/admin/deployments') : null,
		// Whether each collector is there: an admin's view only.
		admin ? locals.api.GET('/v1/admin/collectors') : null
	]);
	const byName = new Map(must(summary).map((row) => [`${row.source_type}/${row.source_name}`, row]));
	// The page works without Prefect: no Run control then.
	const runs: Record<string, SourceRun[]> | null = deployments?.data
		? Object.fromEntries(PRODUCTS.map((type) => [type, runsFor(deployments.data, type)]))
		: null;
	return {
		admin,
		collectors: Object.fromEntries((collectors?.data ?? []).map((c) => [c.name, c.status])),
		overdueHours: hours,
		runs,
		sources: must(sources).map((source) => ({
			...source,
			week: byName.get(`${source.type}/${source.name}`) ?? null
		}))
	};
};

export const actions: Actions = {
	/** Starts one deployment's run for one source, with that source as
	 * its source parameter and the deployment's defaults for the rest. */
	run: async ({ locals, request }) => {
		requireAdmin(locals.user);
		const form = await request.formData();
		const type = String(form.get('type') ?? '');
		const name = String(form.get('name') ?? '');
		const source = `${type}/${name}`;
		const deployments = await locals.api.GET('/v1/admin/deployments');
		if (!deployments.data) return refused(deployments, { source });
		const run = runsFor(deployments.data, type).find((r) => r.id === String(form.get('deployment') ?? ''));
		if (!name || !run) return fail(404, { source, message: 'That run is not offered for this source any more.' });
		const started = await locals.api.POST('/v1/admin/deployments/{deployment_id}/runs', {
			params: { path: { deployment_id: run.id } },
			body: { parameters: { [run.parameter]: name } }
		});
		if (!started.data)
			return fail(started.response.status >= 500 ? 502 : started.response.status, {
				source,
				message: `${run.label} did not start: ${reason(started.error, started.response)}`
			});
		return { source, started: { label: run.label, id: started.data.id, name: started.data.name } };
	}
};
