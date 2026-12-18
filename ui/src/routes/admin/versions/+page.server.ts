import { reason } from '$lib/server/admin';
import type { PageServerLoad } from './$types';

export const load: PageServerLoad = async ({ locals }) => {
	const versions = await locals.api.GET('/v1/admin/versions');
	return {
		versions: versions.data ?? null,
		problem: versions.data ? null : reason(versions.error, versions.response)
	};
};
