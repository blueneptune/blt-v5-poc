/** Administration -> Snowflake: the mirror's schedule, where it copies
 * to, and each run's line per table (docs/snowflake.md). */
import type { components } from '$lib/api/schema';
import { when } from '$lib/format';

export type Deployment = components['schemas']['DeploymentOut'];
export type MirrorRun = components['schemas']['MirrorRunOut'];
export type MirrorLine = components['schemas']['MirrorTableLine'];
export type Target = components['schemas']['SnowflakeTargetOut'];

export const FLOW = 'blt-snowflake-mirror';

/** The mirror's deployment: the scheduled one, if Prefect has several. */
export function mirrorDeployment(deployments: Deployment[]): Deployment | null {
	const mine = deployments.filter((d) => d.flow_name === FLOW);
	return mine.find((d) => d.schedules.length) ?? mine[0] ?? null;
}

/** How a table was read: whole, or only rows changed since a time. */
export function readHow(line: MirrorLine): string {
	return line.since ? `changed since ${when(line.since)}` : 'whole';
}

const count = new Intl.NumberFormat('en-US');

export function rows(value: number | null | undefined): string {
	return value === null || value === undefined ? '—' : count.format(value);
}

/** The lines worth reading first - tables that took rows - and how many
 * took none, which a run lists after a "show" toggle. */
export function splitLines(run: MirrorRun): { copied: MirrorLine[]; unchanged: MirrorLine[] } {
	const copied = run.tables.filter((t) => t.rows > 0);
	const unchanged = run.tables.filter((t) => t.rows === 0);
	return { copied, unchanged };
}

/** The account and where the tables land, as one line. */
export function landing(target: Target): string {
	const where = [target.database, target.schema].filter(Boolean).join('.');
	return [target.account, where].filter(Boolean).join(' · ');
}
