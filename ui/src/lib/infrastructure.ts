/** Infrastructure health (docs/infrastructure.md): servers checked
 * through their iDRACs, as the Infrastructure pages show them. */
import type { components } from '$lib/api/schema';
import type { Power } from '$lib/power';

export type Server = components['schemas']['ServerOut'];
export type ServerDetail = components['schemas']['ServerDetail'];
export type Status = Server['status'];

/** The page's word for each status, worst first: always shown with its
 * colour and icon, never colour alone. */
export const STATUSES: { status: Status; label: string }[] = [
	{ status: 'critical', label: 'Critical' },
	{ status: 'attention', label: 'Not read' },
	{ status: 'warning', label: 'Warning' },
	{ status: 'pending', label: 'Not checked yet' },
	{ status: 'ok', label: 'Healthy' }
];

export function statusLabel(status: Status): string {
	return STATUSES.find((s) => s.status === status)?.label ?? status;
}

/** Card and chip colours for a status (Tailwind classes). */
export function statusTone(status: Status): { card: string; chip: string; text: string } {
	switch (status) {
		case 'critical':
			return {
				card: 'border-red-300 bg-red-50 dark:border-red-900 dark:bg-red-950/40',
				chip: 'bg-red-100 text-red-900 dark:bg-red-950 dark:text-red-200',
				text: 'text-red-900 dark:text-red-200'
			};
		case 'warning':
		case 'attention':
			return {
				card: 'border-amber-300 bg-amber-50 dark:border-amber-800 dark:bg-amber-950/40',
				chip: 'bg-amber-100 text-amber-900 dark:bg-amber-950 dark:text-amber-200',
				text: 'text-amber-900 dark:text-amber-200'
			};
		case 'ok':
			return {
				card: 'bg-card',
				chip: 'bg-emerald-100 text-emerald-900 dark:bg-emerald-950 dark:text-emerald-200',
				text: 'text-emerald-800 dark:text-emerald-300'
			};
		default:
			return { card: 'bg-card', chip: 'bg-muted text-muted-foreground', text: 'text-muted-foreground' };
	}
}

/** How many servers are in each status. */
export function counts(servers: Server[]): Record<Status, number> {
	const found: Record<Status, number> = { critical: 0, attention: 0, warning: 0, pending: 0, ok: 0 };
	for (const server of servers) found[server.status]++;
	return found;
}

/** Why the last check did not read a server, in a few words. */
export function checkProblem(server: Pick<Server, 'check_state' | 'error'>): string | null {
	switch (server.check_state) {
		case 'untrusted':
			return 'Its certificate needs approving before blt signs in.';
		case 'sign_in_failed':
			return 'The iDRAC refused the user name and password.';
		case 'unreachable':
			return 'The iDRAC did not answer.';
		case 'error':
			return server.error ?? 'The check failed.';
		default:
			return null;
	}
}

/** The banner's lines: servers with critical problems, ones not read,
 * and ones still on Dell's factory credentials. */
export function bannerLines(servers: Server[]): { name: string; text: string; tone: 'critical' | 'warning' }[] {
	const lines: { name: string; text: string; tone: 'critical' | 'warning' }[] = [];
	for (const server of servers) {
		if (server.status === 'critical') {
			const first = server.problems.find((p) => p.severity === 'Critical') ?? server.problems[0];
			const more = server.critical_count > 1 ? ` (and ${server.critical_count - 1} more)` : '';
			lines.push({
				name: server.name,
				tone: 'critical',
				text: `${server.name}: ${first ? first.text : 'critical health'}${more}`
			});
		} else if (server.status === 'attention') {
			lines.push({ name: server.name, tone: 'warning', text: `${server.name}: ${checkProblem(server)}` });
		}
	}
	for (const server of servers) {
		if (server.default_credentials)
			lines.push({
				name: server.name,
				tone: 'warning',
				text: `${server.name} is signed in to with Dell's factory credentials: give its iDRAC a password of its own.`
			});
	}
	return lines;
}

// --- the report (redfish_sdk.HealthReport), as the API passes it on ---

export type Health = 'OK' | 'Warning' | 'Critical' | null;

export interface Drive {
	id: string;
	name: string;
	model: string | null;
	serial_number: string | null;
	media_type: string | null;
	protocol: string | null;
	capacity_bytes: number | null;
	health: Health;
	state: string | null;
	failure_predicted: boolean;
	life_left_percent: number | null;
	raid_status: string | null;
}

export interface Volume {
	id: string;
	name: string;
	raid_type: string | null;
	capacity_bytes: number | null;
	health: Health;
	state: string | null;
	raid_status: string | null;
}

export interface Controller {
	id: string;
	name: string;
	model: string | null;
	firmware_version: string | null;
	health: Health;
	drives: Drive[];
	volumes: Volume[];
}

export interface Component {
	kind: 'power_supply' | 'fan' | 'temperature' | 'module';
	name: string;
	health: Health;
	state: string | null;
	reading: number | null;
	unit: string | null;
}

export interface Alert {
	severity: 'Warning' | 'Critical';
	message: string;
	message_id: string | null;
	at: string | null;
	origin: string | null;
}

export interface Enclosure {
	id: string;
	name: string;
	model: string | null;
	service_tag: string | null;
	serial_number: string | null;
	health: Health;
	state: string | null;
	controller: string | null;
	drive_count: number | null;
	components: Component[];
	power: Power | null;
}

export interface Report {
	read_at: string;
	identity: Record<string, string | null>;
	health: Health;
	subsystems: { name: string; health: Health }[];
	components: Component[];
	controllers: Controller[];
	/** Not in reports from before redfish-sdk 0.2.0. */
	power?: Power | null;
	enclosures?: Enclosure[];
	active_alerts: Alert[];
	log: Alert[];
	missing: string[];
}

/** The report, if the server has been read. */
export function reportOf(server: ServerDetail): Report | null {
	return (server.report as unknown as Report | null) ?? null;
}

/** Colour for one part's Redfish health. */
export function healthText(health: Health): string {
	if (health === 'Critical') return 'text-red-700 dark:text-red-300';
	if (health === 'Warning') return 'text-amber-700 dark:text-amber-300';
	if (health === 'OK') return 'text-emerald-700 dark:text-emerald-300';
	return 'text-muted-foreground';
}

/** A drive's state in words: its RAID status where Dell gives one, a
 * predicted failure, an SSD near the end of its life. */
export function driveNote(drive: Drive): string {
	const notes: string[] = [];
	if (drive.raid_status) notes.push(drive.raid_status);
	if (drive.failure_predicted) notes.push('failure predicted');
	if (drive.life_left_percent !== null && drive.life_left_percent <= 10)
		notes.push(`${drive.life_left_percent}% life left`);
	return notes.join(', ');
}

/** A reading with its unit, as people write them. */
export function reading(component: Component): string {
	if (component.reading === null) return '';
	const unit = component.unit === 'Cel' ? '°C' : component.unit === '%' ? '%' : ` ${component.unit ?? ''}`;
	return `${component.reading}${unit}`.trim();
}

export const KINDS: { kind: Component['kind']; label: string }[] = [
	{ kind: 'power_supply', label: 'Power supplies' },
	{ kind: 'fan', label: 'Fans' },
	{ kind: 'temperature', label: 'Temperatures' }
];

/** An enclosure's parts, as listed: its management modules too. */
export const ENCLOSURE_KINDS: { kind: Component['kind']; label: string }[] = [
	...KINDS,
	{ kind: 'module', label: 'Management modules' }
];
