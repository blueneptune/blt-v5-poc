import { describe, expect, it } from 'vitest';
import { bannerLines, checkProblem, counts, driveNote, reading, type Drive, type Server } from './infrastructure';

function server(overrides: Partial<Server>): Server {
	return {
		name: 'srv',
		kind: 'idrac',
		address: 'https://10.0.0.1',
		status: 'ok',
		check_state: 'ok',
		health: 'OK',
		storage_health: 'OK',
		critical_count: 0,
		warning_count: 0,
		problems: [],
		model: 'PowerEdge R750',
		service_tag: 'ABC1234',
		serial_number: null,
		host_name: null,
		generation: 'iDRAC9',
		firmware: '7.00.00.181',
		power_state: 'On',
		power_watts: null,
		power_average_watts: null,
		power_peak_watts: null,
		power_capacity_watts: null,
		location: null,
		rack: null,
		enclosure_count: 0,
		default_credentials: false,
		trust: 'pinned',
		pinned_sha256: null,
		presented: null,
		error: null,
		checked_at: null,
		last_read_at: null,
		...overrides
	};
}

describe('bannerLines', () => {
	it('names the first critical problem, then the unread servers, then factory credentials', () => {
		const lines = bannerLines([
			server({ name: 'ok-one' }),
			server({
				name: 'db01',
				status: 'critical',
				critical_count: 2,
				problems: [
					{ severity: 'Critical', area: 'storage', text: 'Drive Physical Disk 0:1:2 (Failed) is Critical' },
					{ severity: 'Critical', area: 'alert', text: 'Drive 2 is removed.' }
				]
			}),
			server({ name: 'app02', status: 'attention', check_state: 'unreachable' }),
			server({ name: 'old13g', default_credentials: true })
		]);
		expect(lines.map((l) => [l.name, l.tone])).toEqual([
			['db01', 'critical'],
			['app02', 'warning'],
			['old13g', 'warning']
		]);
		expect(lines[0].text).toBe('db01: Drive Physical Disk 0:1:2 (Failed) is Critical (and 1 more)');
		expect(lines[1].text).toBe('app02: The iDRAC did not answer.');
		expect(lines[2].text).toContain("Dell's factory credentials");
	});

	it('says nothing when all is well', () => {
		expect(bannerLines([server({}), server({ status: 'warning', warning_count: 1 })])).toEqual([]);
	});
});

describe('counts and checkProblem', () => {
	it('counts each status', () => {
		const found = counts([server({}), server({ status: 'critical' }), server({ status: 'critical' })]);
		expect(found).toEqual({ critical: 2, attention: 0, warning: 0, pending: 0, ok: 1 });
	});

	it('explains a check that did not read the server', () => {
		expect(checkProblem({ check_state: 'untrusted', error: null })).toMatch(/certificate/);
		expect(checkProblem({ check_state: 'sign_in_failed', error: null })).toMatch(/refused/);
		expect(checkProblem({ check_state: 'error', error: 'boom' })).toBe('boom');
		expect(checkProblem({ check_state: 'ok', error: null })).toBeNull();
	});
});

describe('drives and readings', () => {
	const drive: Drive = {
		id: 'd',
		name: 'SSD 1',
		model: null,
		serial_number: null,
		media_type: 'SSD',
		protocol: 'SATA',
		capacity_bytes: null,
		health: 'Warning',
		state: 'Enabled',
		failure_predicted: true,
		life_left_percent: 6,
		raid_status: 'Online'
	};

	it('notes RAID status, predicted failure and a worn SSD', () => {
		expect(driveNote(drive)).toBe('Online, failure predicted, 6% life left');
		expect(driveNote({ ...drive, failure_predicted: false, life_left_percent: 90, raid_status: null })).toBe('');
	});

	it('writes readings with their units', () => {
		expect(reading({ kind: 'temperature', name: 't', health: 'OK', state: null, reading: 22, unit: 'Cel' })).toBe('22°C');
		expect(reading({ kind: 'fan', name: 'f', health: 'OK', state: null, reading: 7800, unit: 'RPM' })).toBe('7800 RPM');
		expect(reading({ kind: 'fan', name: 'f', health: 'OK', state: null, reading: 32, unit: '%' })).toBe('32%');
		expect(reading({ kind: 'fan', name: 'f', health: 'OK', state: null, reading: null, unit: 'RPM' })).toBe('');
	});
});
