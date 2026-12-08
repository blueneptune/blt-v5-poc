import { fail } from '@sveltejs/kit';
import { refused, requireAdmin } from '$lib/server/admin';
import { must } from '$lib/server/api';
import { allowed } from '$lib/server/auth';
import type { Actions, PageServerLoad } from './$types';

export const load: PageServerLoad = async ({ locals }) => {
	const servers = await locals.api.GET('/v1/infrastructure/servers');
	return { servers: must(servers), admin: allowed(locals.user, 'admin') };
};

function name(form: FormData): string {
	return String(form.get('name') ?? '').trim();
}

export const actions: Actions = {
	/** Checks one server now, on the worker that reaches it. */
	check: async ({ locals, request }) => {
		requireAdmin(locals.user);
		const server = name(await request.formData());
		if (!server) return fail(400, { server, message: 'Which server?' });
		const run = await locals.api.POST('/v1/admin/infrastructure/servers/{server_name}/check', {
			params: { path: { server_name: server } }
		});
		if (!run.data) return refused(run, { server });
		return { server, started: { id: run.data.id, name: run.data.name } };
	},

	/** Pins the certificate the server presented - the one whose
	 * fingerprint the admin compared - and checks it again. */
	trust: async ({ locals, request }) => {
		requireAdmin(locals.user);
		const form = await request.formData();
		const server = name(form);
		const sha256 = String(form.get('sha256') ?? '');
		const trusted = await locals.api.POST('/v1/admin/infrastructure/servers/{server_name}/trust', {
			params: { path: { server_name: server } },
			body: { sha256 }
		});
		if (!trusted.data) return refused(trusted, { server });
		return {
			server,
			trusted: true,
			started: trusted.data.run ? { id: trusted.data.run.id, name: trusted.data.run.name } : undefined
		};
	}
};
