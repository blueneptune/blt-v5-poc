import { error } from '@sveltejs/kit';
import { must } from '$lib/server/api';
import type { PageServerLoad } from './$types';

export const load: PageServerLoad = async ({ locals, params }) => {
	const server = await locals.api.GET('/v1/infrastructure/servers/{server_name}', {
		params: { path: { server_name: params.name } }
	});
	if (server.response.status === 404) error(404, `No server ${params.name}`);
	return { server: must(server) };
};
