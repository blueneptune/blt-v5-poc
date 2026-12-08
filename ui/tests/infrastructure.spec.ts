/**
 * The Infrastructure pages, against the fake API's servers - made by
 * blt's own iDRAC check from the Redfish simulator (fake-infrastructure.ts).
 * Each test also fails on any browser error.
 */
import { expect, test as base } from '@playwright/test';

const test = base.extend<{ errors: string[] }>({
	errors: [
		async ({ page }, use) => {
			const errors: string[] = [];
			page.on('pageerror', (e) => errors.push(e.message));
			page.on('console', (m) => m.type() === 'error' && errors.push(m.text()));
			await use(errors);
			expect(errors, 'browser errors').toEqual([]);
		},
		{ auto: true }
	]
});

test('the side panel links to it', async ({ page }) => {
	await page.goto('/');
	await page.getByRole('link', { name: 'Infrastructure', exact: true }).first().click();
	await expect(page).toHaveURL(/\/infrastructure$/);
	await expect(page.getByRole('heading', { name: 'Infrastructure health' })).toBeVisible();
});

test('the banner names critical servers, unread ones and factory credentials', async ({ page }) => {
	await page.goto('/infrastructure');
	const banner = page.getByRole('alert').first();
	await expect(banner).toContainText('r750-db02: Controller PERC H755 Front is Critical');
	await expect(banner).toContainText('r640-old01: The iDRAC did not answer.');
	await expect(banner).toContainText("r730-legacy is signed in to with Dell's factory credentials");
	// Worst first, each card coloured and labelled by its status.
	const statuses = await page.locator('[data-status]').evaluateAll((cards) => cards.map((c) => c.getAttribute('data-status')));
	expect(statuses.slice(0, 3)).toEqual(['critical', 'critical', 'critical']);
	expect(statuses.at(-1)).toBe('ok');
	await expect(page.locator('#server-r750-db02')).toContainText('Critical');
	await expect(page.locator('#server-r730-legacy [data-default-credentials]')).toBeVisible();
});

test('the status chips filter the cards', async ({ page }) => {
	await page.goto('/infrastructure');
	await expect(page.locator('[data-status]')).toHaveCount(10);
	await page.getByRole('button', { name: '2 Warning' }).click();
	await expect(page.locator('[data-status]')).toHaveCount(2);
	await expect(page.locator('[data-status="warning"]')).toHaveCount(2);
	await page.getByRole('button', { name: 'Show all 10' }).click();
	await expect(page.locator('[data-status]')).toHaveCount(10);
});

test("a server's page: its drives, virtual disks, power, alerts and log", async ({ page }) => {
	await page.goto('/infrastructure/r750-db02');
	await expect(page.getByRole('heading', { name: 'r750-db02' })).toBeVisible();
	await expect(page.getByText('PowerEdge R750', { exact: true })).toBeVisible();
	const drives = page.getByRole('table').filter({ has: page.getByText('Drives') }).first();
	await expect(drives.getByRole('row').filter({ hasText: 'Physical Disk 0:1:2' })).toContainText('Failed');
	await expect(page.getByRole('row').filter({ hasText: 'RAID5' })).toContainText('Degraded');
	await expect(page.getByRole('heading', { name: 'Active alerts' })).toBeVisible();
	await expect(page.getByText('Drive 2 is removed from disk drive bay 0.').first()).toBeVisible();
	await expect(page.getByRole('heading', { name: 'Power and cooling' })).toBeVisible();
	await expect(page.getByText('System Board Inlet Temp')).toBeVisible();
	await expect(page.locator('[aria-label="Recent checks, oldest first"] span')).toHaveCount(13);
});

test('an iDRAC8 says it has no active alerts and keeps to its event log', async ({ page }) => {
	await page.goto('/infrastructure/r730-file01');
	await expect(page.getByText('iDRAC8 does not report active alerts')).toBeVisible();
	await expect(page.getByText('failure predicted').first()).toBeVisible();
	await expect(page.getByText('6% life left')).toBeVisible();
});

test('an admin approves a presented certificate in place', async ({ page }) => {
	await page.goto('/infrastructure');
	const card = page.locator('#server-r660-new01');
	await expect(card).toContainText('Certificate to approve');
	await expect(card).toContainText('SHA-256');
	await card.getByRole('button', { name: 'The fingerprint matches: trust it' }).click();
	await expect(card.locator('[data-run-started]')).toContainText('Trusted; checking');
	await expect(card).not.toContainText('Certificate to approve');
	await expect(page).toHaveURL(/\/infrastructure$/);
});

test('an admin checks a server now, staying on the page', async ({ page }) => {
	await page.goto('/infrastructure');
	const card = page.locator('#server-r770-app01');
	await card.getByRole('button', { name: 'Check now' }).click();
	await expect(card.locator('[data-run-started]')).toContainText('Checking: idrac-r770-app01');
	await expect(page).toHaveURL(/\/infrastructure$/);
});

test('administration: add a server, then remove it with a second click', async ({ page }) => {
	await page.goto('/admin/infrastructure');
	await expect(page.locator('[data-server="r750-db02"]')).toBeVisible();
	await expect(page.locator('[data-server="r730-legacy"]')).toContainText('root');
	await page.getByLabel('Name in blt').fill('r660-test01');
	await page.getByLabel('iDRAC address').fill('idrac-r660-test01.example.com');
	await page.getByLabel('iDRAC user').fill('blt');
	await page.getByLabel('Password', { exact: true }).fill('not-shown-again');
	await page.getByRole('button', { name: 'Add and check' }).click();
	await expect(page.getByText('r660-test01 added and being checked')).toBeVisible();
	const row = page.locator('[data-server="r660-test01"]');
	await expect(row).toContainText('https://idrac-r660-test01.example.com');
	await expect(row).toContainText('not trusted yet');
	await expect(page.locator('body')).not.toContainText('not-shown-again');

	await row.getByRole('button', { name: 'Remove' }).click();
	await row.getByRole('button', { name: 'Remove it and its history' }).click();
	await expect(row).toHaveCount(0);
});
