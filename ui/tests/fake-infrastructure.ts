/**
 * The fake API's infrastructure routes, for the page tests. The servers
 * and their reports in fake-infrastructure.json were made by blt's own
 * iDRAC check against the Redfish simulator (yoki-py-redfish-sdk) and
 * read back through the real API, so they have the API's real shapes.
 */
import { readFileSync } from 'node:fs';
import type { components } from '../src/lib/api/schema';

type ServerOut = components['schemas']['ServerOut'];
type ServerDetail = components['schemas']['ServerDetail'];
type IdracOut = components['schemas']['IdracOut'];
type PowerOut = components['schemas']['PowerOut'];
type Answer = [number, unknown];

const fixture = JSON.parse(readFileSync(new URL('./fake-infrastructure.json', import.meta.url), 'utf8')) as {
	servers: ServerOut[];
	details: Record<string, ServerDetail>;
	/** By window: 24 and 168 hours. */
	power: Record<string, PowerOut>;
};

const servers: ServerOut[] = structuredClone(fixture.servers);
const details: Record<string, ServerDetail> = structuredClone(fixture.details);
const blocks: IdracOut[] = servers.map((s) => ({
	name: s.name,
	address: s.address,
	username: s.default_credentials ? 'root' : 'blt',
	has_password: true,
	trust: s.trust,
	pinned_sha256: s.pinned_sha256,
	ca_sha256: null,
	collector: null,
	collect: true,
	updated: '2026-12-08T12:00:00Z'
}));
let runs = 0;

function run(name: string) {
	runs += 1;
	return {
		id: `00000000-0000-4000-8000-${String(runs).padStart(12, '0')}`,
		name: `idrac-${name}`,
		flow_name: 'blt-infrastructure-check-servers',
		deployment_id: null,
		deployment_name: 'by-hand',
		state_type: 'SCHEDULED',
		state_name: 'Scheduled',
		message: null,
		parameters: { servers: [name] },
		expected_start_time: null,
		start_time: null,
		end_time: null,
		total_run_time: 0,
		work_queue_name: 'default'
	};
}

export function infrastructure(method: string, path: string, body: any, query?: URLSearchParams): Answer | null {
	if (path === '/v1/infrastructure/servers') return [200, servers];
	if (path === '/v1/infrastructure/power') {
		const hours = query?.get('hours') ?? '24';
		const power = fixture.power[hours] ?? { ...fixture.power['168'], hours: Number(hours) };
		return [200, power];
	}
	let m = path.match(/^\/v1\/infrastructure\/servers\/([a-z0-9-]+)$/);
	if (m) return details[m[1]] ? [200, details[m[1]]] : [404, { detail: `No server '${m[1]}'` }];

	if (path === '/v1/admin/infrastructure/servers' && method === 'GET') return [200, blocks];
	if (path === '/v1/admin/infrastructure/servers' && method === 'POST') {
		if (blocks.some((b) => b.name === body.name)) return [409, { detail: `A server '${body.name}' exists` }];
		const address = String(body.address).includes('://') ? body.address : `https://${body.address}`;
		const block: IdracOut = {
			name: body.name,
			address,
			username: body.username,
			has_password: true,
			trust: body.ca_certificate ? 'ca' : 'none',
			pinned_sha256: null,
			ca_sha256: null,
			collector: body.collector,
			collect: true,
			updated: '2026-12-08T12:00:00Z'
		};
		blocks.push(block);
		const server = { ...servers[0], name: body.name, address, status: 'pending', check_state: 'pending', problems: [], presented: null } as ServerOut;
		servers.push(server);
		details[body.name] = { ...server, report: null, checks: [] };
		return [201, { server: block, run: run(body.name) }];
	}
	m = path.match(/^\/v1\/admin\/infrastructure\/servers\/([a-z0-9-]+)(\/check|\/trust)?$/);
	if (m) {
		const [, name, action] = m;
		const block = blocks.find((b) => b.name === name);
		if (!block) return [404, { detail: `No server '${name}'` }];
		if (action === '/check') return [201, run(name)];
		if (action === '/trust') {
			const server = servers.find((s) => s.name === name)!;
			const norm = (v: string) => v.replace(/:/g, '').toUpperCase();
			if (!server.presented || norm(server.presented.sha256) !== norm(body.sha256))
				return [409, { detail: `${name} has no untrusted certificate on record` }];
			block.trust = 'pinned';
			block.pinned_sha256 = server.presented.sha256;
			Object.assign(server, { trust: 'pinned', pinned_sha256: server.presented.sha256, presented: null });
			return [200, { server: block, run: run(name) }];
		}
		if (method === 'PATCH') {
			for (const key of ['address', 'username', 'collect'] as const) if (body[key] !== undefined) (block as any)[key] = body[key];
			if (body.clear_pin) Object.assign(block, { trust: 'none', pinned_sha256: null });
			return [200, block];
		}
		if (method === 'DELETE') {
			blocks.splice(blocks.indexOf(block), 1);
			servers.splice(
				servers.findIndex((s) => s.name === name),
				1
			);
			delete details[name];
			return [204, null];
		}
	}
	return null;
}
