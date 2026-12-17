import { fail, redirect } from '@sveltejs/kit';
import { reason, refused, requireAdmin } from '$lib/server/admin';
import { mirrorDeployment } from '$lib/snowflake';
import type { Actions, PageServerLoad } from './$types';

export const load: PageServerLoad = async ({ locals }) => {
	const [deployments, target, runs] = await Promise.all([
		locals.api.GET('/v1/admin/deployments'),
		locals.api.GET('/v1/admin/snowflake'),
		locals.api.GET('/v1/snowflake/runs', { params: { query: { limit: 30 } } })
	]);
	return {
		// Each part on its own: the runs show even when Prefect is away.
		deployment: deployments.data ? mirrorDeployment(deployments.data) : null,
		schedulesProblem: deployments.data ? null : reason(deployments.error, deployments.response),
		target: target.data ?? null,
		targetProblem: target.data ? null : reason(target.error, target.response),
		runs: runs.data ?? [],
		runsProblem: runs.data ? null : reason(runs.error, runs.response)
	};
};

async function mirror(locals: App.Locals) {
	const deployments = await locals.api.GET('/v1/admin/deployments');
	if (!deployments.data) return { problem: refused(deployments) };
	const found = mirrorDeployment(deployments.data);
	if (!found) return { problem: fail(404, { message: 'Prefect has no blt-snowflake-mirror deployment: the worker registers it.' }) };
	return { found };
}

export const actions: Actions = {
	run: async ({ locals, request }) => {
		requireAdmin(locals.user);
		const form = await request.formData();
		const { found, problem } = await mirror(locals);
		if (!found) return problem;
		const run = await locals.api.POST('/v1/admin/deployments/{deployment_id}/runs', {
			params: { path: { deployment_id: found.id } },
			body: { parameters: { full: form.get('full') === 'on' } }
		});
		if (!run.data) return refused(run);
		redirect(303, `/admin/runs/${run.data.id}`);
	},

	pause: async ({ locals, request }) => {
		requireAdmin(locals.user);
		const form = await request.formData();
		const { found, problem } = await mirror(locals);
		if (!found) return problem;
		const params = { params: { path: { deployment_id: found.id } } };
		const result =
			form.get('paused') === 'true'
				? await locals.api.POST('/v1/admin/deployments/{deployment_id}/pause', params)
				: await locals.api.POST('/v1/admin/deployments/{deployment_id}/resume', params);
		if (!result.data) return refused(result);
	}
};
