import { fail } from '@sveltejs/kit';
import { refused, requireAdmin } from '$lib/server/admin';
import type { components } from '$lib/api/schema';
import type { Actions, PageServerLoad } from './$types';

type Patch = components['schemas']['IdracPatch'];

export const load: PageServerLoad = async ({ locals }) => {
	const [servers, collectors] = await Promise.all([
		locals.api.GET('/v1/admin/infrastructure/servers'),
		locals.api.GET('/v1/admin/collectors')
	]);
	return {
		servers: servers.data ?? [],
		// Prefect down: the page says so rather than showing no servers.
		unavailable: servers.data ? null : `Prefect could not be asked (${servers.response.status}).`,
		collectors: collectors.data ?? []
	};
};

function text(form: FormData, name: string): string {
	return String(form.get(name) ?? '').trim();
}

export const actions: Actions = {
	/** Saves the server's block and starts its first check. */
	add: async ({ locals, request }) => {
		requireAdmin(locals.user);
		const form = await request.formData();
		const name = text(form, 'name');
		const added = await locals.api.POST('/v1/admin/infrastructure/servers', {
			body: {
				name,
				address: text(form, 'address'),
				username: text(form, 'username'),
				password: String(form.get('password') ?? ''),
				ca_certificate: text(form, 'ca_certificate') || null,
				collector: text(form, 'collector') || null,
				collect: true
			}
		});
		if (!added.data) return refused(added, { action: 'add', name });
		return { action: 'add', name, added: true, run: added.data.run?.id ?? null };
	},

	/** Changes one server: a new password (and user), address, or
	 * whether it is checked; or forgets its approved certificate. */
	change: async ({ locals, request }) => {
		requireAdmin(locals.user);
		const form = await request.formData();
		const name = text(form, 'name');
		const body: Patch = { clear_pin: form.get('clear_pin') === 'true' };
		for (const key of ['address', 'username'] as const) if (text(form, key)) body[key] = text(form, key);
		if (String(form.get('password') ?? '')) body.password = String(form.get('password'));
		if (form.has('collect')) body.collect = form.get('collect') === 'true';
		if (Object.keys(body).length === 1 && !body.clear_pin) return fail(400, { action: 'change', name, message: 'Nothing to change.' });
		const changed = await locals.api.PATCH('/v1/admin/infrastructure/servers/{server_name}', {
			params: { path: { server_name: name } },
			body
		});
		if (!changed.data) return refused(changed, { action: 'change', name });
		// A new sign-in or address: check it at once.
		if (body.password || body.address || body.username || body.clear_pin)
			await locals.api.POST('/v1/admin/infrastructure/servers/{server_name}/check', {
				params: { path: { server_name: name } }
			});
		return { action: 'change', name, changed: true };
	},

	remove: async ({ locals, request }) => {
		requireAdmin(locals.user);
		const name = text(await request.formData(), 'name');
		const removed = await locals.api.DELETE('/v1/admin/infrastructure/servers/{server_name}', {
			params: { path: { server_name: name } }
		});
		if (removed.response.status !== 204) return refused(removed, { action: 'remove', name });
		return { action: 'remove', name, removed: true };
	}
};
