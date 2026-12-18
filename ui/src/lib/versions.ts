/** Administration -> Versions: which versions each part of blt runs
 * (GET /v1/admin/versions, blt.versions). */
import type { components } from '$lib/api/schema';

export type Versions = components['schemas']['VersionsOut'];
export type Machine = components['schemas']['MachineVersions'];

/** The packages a worker reports, in the order they are shown; any
 * other a machine reports comes after, by name (blt.versions). */
export const PACKAGE_ORDER = [
	'blt',
	'prefect',
	'sdk-primer',
	'commvault-sdk',
	'netbackup-sdk',
	'rubrik-sdk',
	'redfish-sdk',
	'snowflake-connector-python',
	'prefect-kubernetes'
];

export function packageNames(packages: Record<string, string>): string[] {
	const known = PACKAGE_ORDER.filter((name) => name in packages);
	const others = Object.keys(packages)
		.filter((name) => !PACKAGE_ORDER.includes(name))
		.sort();
	return [...known, ...others];
}

export function machineLabel(machine: Machine): string {
	return machine.role === 'worker' ? `blt's worker on ${machine.host}` : `Collector ${machine.name} on ${machine.host}`;
}

export interface MachineLine {
	machine: Machine;
	label: string;
	/** Runs another blt release than the API. */
	behind: boolean;
	/** Packages whose version is not blt's worker's (blt's: not the API's). */
	differs: string[];
}

/** Each machine beside what it should run: blt's release as the API
 * has it, every other package as blt's own worker has it - both are
 * built from the same release. */
export function compare(versions: Versions): MachineLine[] {
	const worker = versions.machines.find((m) => m.role === 'worker');
	return versions.machines.map((machine) => {
		const differs = Object.entries(machine.packages)
			.filter(([name, version]) => {
				const expected = name === 'blt' ? versions.api.blt : worker?.packages[name];
				return expected !== undefined && version !== expected;
			})
			.map(([name]) => name);
		return {
			machine,
			label: machineLabel(machine),
			behind: machine.packages.blt !== undefined && machine.packages.blt !== versions.api.blt,
			differs
		};
	});
}

/** One sentence for the top of the page. */
export function summary(versions: Versions, lines: MachineLine[]): string {
	const release = versions.api.blt;
	if (!lines.length) return `blt's API runs ${release}. No worker or collector has reported what it runs yet.`;
	const behind = lines.filter((line) => line.behind);
	const odd = lines.filter((line) => !line.behind && line.differs.length);
	if (!behind.length && !odd.length) {
		return lines.length === 1 ? `Everything runs ${release}.` : `Everything runs ${release}, on all ${lines.length} machines.`;
	}
	const parts = behind.map((line) => `${line.label} runs ${line.machine.packages.blt}`);
	parts.push(...odd.map((line) => `${line.label} has other versions of ${line.differs.join(', ')}`));
	return `blt's API runs ${release}; ${parts.join('; ')}.`;
}
