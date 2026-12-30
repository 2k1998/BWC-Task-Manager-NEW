import { test, expect, type Page } from '@playwright/test';
import * as fs from 'fs';
import * as path from 'path';

const API_URL = process.env.API_URL || 'http://localhost:8000';
const ADMIN_EMAIL = process.env.E2E_ADMIN_EMAIL || 'kabaniskostas1998@gmail.com';
const ADMIN_PASSWORD = process.env.E2E_ADMIN_PASSWORD || 'Administrator';

const PNG_BYTES = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==',
  'base64',
);

test.describe.configure({ mode: 'serial' });

async function loginWithCredentials(page: Page, email: string, password: string) {
  await page.goto('/login', { waitUntil: 'domcontentloaded', timeout: 30000 });
  await page.locator('#email').waitFor({ state: 'visible', timeout: 20000 });

  const tokens = await page.evaluate(
    async ([apiUrl, username, pwd]) => {
      const resp = await fetch(`${apiUrl}/auth/login`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username_or_email: username, password: pwd }),
      });
      if (!resp.ok) {
        const detail = await resp.text();
        throw new Error(`Login failed for ${username}: ${resp.status} ${detail}`);
      }
      return resp.json() as Promise<{ access_token: string; refresh_token: string }>;
    },
    [API_URL, email, password],
  );

  await page.evaluate((t) => {
    localStorage.setItem('access_token', t.access_token);
    localStorage.setItem('refresh_token', t.refresh_token);
  }, tokens);
}

async function openProfile(page: Page) {
  await page.context().addCookies([
    { name: 'NEXT_LOCALE', value: 'en', url: 'http://localhost:3001' },
  ]);
  await loginWithCredentials(page, ADMIN_EMAIL, ADMIN_PASSWORD);
  await page.goto('/profile', { waitUntil: 'domcontentloaded', timeout: 30000 });
  await expect(page.getByRole('heading', { name: 'Edit Profile' })).toBeVisible({ timeout: 20000 });
}

test('saving a profile photo uploads it and shows it immediately', async ({ page }) => {
  await openProfile(page);

  const filePath = path.join(__dirname, 'fixtures', 'profile-avatar.png');
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  fs.writeFileSync(filePath, PNG_BYTES);

  const uploadResponse = page.waitForResponse(
    (res) => res.url().includes('/profile/me/photo') && res.request().method() === 'POST',
    { timeout: 20000 },
  );
  await page.locator('input[type="file"]').setInputFiles(filePath);
  await page.getByRole('button', { name: 'Save' }).click();

  const uploaded = await uploadResponse;
  expect(uploaded.status()).toBe(200);
  const payload = await uploaded.json();
  expect(payload.profile_photo_url).toMatch(/\/profile\/.+\/photo/);

  await expect(page.locator('img[alt]').first()).toBeVisible({ timeout: 15000 });

  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByRole('heading', { name: 'Edit Profile' })).toBeVisible({ timeout: 20000 });
  await expect(page.locator('img[alt]').first()).toBeVisible({ timeout: 15000 });
});

test('rejects a non-image profile photo with a visible error', async ({ page }) => {
  await openProfile(page);

  const filePath = path.join(__dirname, 'fixtures', 'not-an-image.txt');
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  fs.writeFileSync(filePath, 'hello');

  await page.locator('input[type="file"]').setInputFiles(filePath);
  await expect(page.getByRole('main').getByText('Please choose a JPEG, PNG, WEBP, or GIF image.')).toBeVisible();
});
