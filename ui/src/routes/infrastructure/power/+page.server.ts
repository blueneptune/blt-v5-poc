import { must } from '$lib/server/api';
import { windowHours } from '$lib/power';
import type { PageServerLoad } from './$types';

export const load: PageServerLoad = async ({ locals, url }) => {
	const hours = windowHours(url.searchParams.get('hours'));
	const power = await locals.api.GET('/v1/infrastructure/power', { params: { query: { hours } } });
	return { power: must(power), hours };
};
