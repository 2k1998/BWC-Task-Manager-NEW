import { test, expect, type Page } from '@playwright/test';

const id = '11111111-2222-4333-8444-555555555555';
const ownerId = 'aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee';
const car = {
  id,
  make: 'Toyota',
  model: 'Yaris',
  license_plate: 'TEST-1',
  status: 'available',
  year: 2022,
};
const company = {
  id,
  name: 'Static export company',
  afm: '123456789',
  created_at: '2026-10-13T08:00:00Z',
  updated_at: '2026-10-13T08:00:00Z',
};

async function mockSession(page: Page, kind: 'car' | 'company') {
  await page.addInitScript(() => {
    localStorage.setItem('access_token', 'detail-regression-token');
    localStorage.setItem('refresh_token', 'detail-regression-refresh-token');
    document.cookie = 'NEXT_LOCALE=en;path=/';
  });
  const requests: string[] = [];
  await page.route('**/*', async (route) => {
    if (new URL(route.request().url()).origin !== 'http://localhost:8000') {
      return route.continue();
    }
    const corsHeaders = {
      'access-control-allow-origin': '*',
      'access-control-allow-headers': '*',
      'access-control-allow-methods': '*',
    };
    if (route.request().method() === 'OPTIONS') {
      return route.fulfill({ status: 204, headers: corsHeaders });
    }
    if (!['fetch', 'xhr'].includes(route.request().resourceType())) return route.continue();
    const path = new URL(route.request().url()).pathname.replace(/\/$/, '');
    let body: unknown = {};
    if (path.endsWith('/auth/me')) {
      body = {
        id: ownerId, username: 'detail-tester', email: 'detail@example.test',
        first_name: 'Detail', last_name: 'Tester', user_type: 'Admin', is_active: true,
      };
    } else if (path.endsWith('/auth/me/module-permissions')) {
      body = { permissions: { cars: 'view', companies: 'view' } };
    } else if (path.endsWith('/profile/me')) {
      body = { language: 'en' };
    } else if (path.endsWith('/cars') && kind === 'car') {
      body = { cars: [car], total: 1, page: 1, page_size: 50 };
    } else if (/\/cars\/[^/]+$/.test(path) && kind === 'car' && !path.endsWith('/financials')) {
      requests.push(path);
      body = { car, maintenance: null };
    } else if (path.endsWith('/financials') && kind === 'car') {
      body = { incomes: [], expenses: [], total_income: 0, total_expenses: 0, profit: 0 };
    } else if (path.endsWith('/companies') && kind === 'company') {
      body = { companies: [company], total: 1, page: 1, page_size: 50 };
    } else if (/\/companies\/[^/]+$/.test(path) && kind === 'company') {
      requests.push(path);
      body = company;
    } else if (path.endsWith('/notifications/unread-count')) {
      body = { unread_count: 0 };
    } else if (path.endsWith('/presence')) {
      body = { users: [] };
    } else {
      if (route.request().headers()['rsc'] === '1') return route.continue();
      body = { notifications: [], users: [], items: [], total: 0, unread_count: 0 };
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(body),
      headers: corsHeaders,
    });
  });
  return requests;
}

test('car detail opens from the list and on refresh', async ({ page }) => {
  const requests = await mockSession(page, 'car');
  await page.goto('/cars/');
  await page.getByText(car.license_plate, { exact: false }).first().click();
  await expect(page).toHaveURL(new RegExp(`/cars/detail/\\?id=${id}$`));
  await expect(page.getByRole('heading', { name: `${car.make} ${car.model}` })).toBeVisible();
  await page.reload();
  await expect(page.getByRole('heading', { name: `${car.make} ${car.model}` })).toBeVisible();
  expect(requests).toContain(`/cars/${id}`);
});

test('car detail opens directly on static hosting', async ({ page }) => {
  await mockSession(page, 'car');
  const response = await page.goto(`/cars/detail/?id=${id}`);
  expect(response?.status()).toBe(200);
  await expect(page.getByRole('heading', { name: `${car.make} ${car.model}` })).toBeVisible();
});

test('company detail opens from the list and on refresh', async ({ page }) => {
  const requests = await mockSession(page, 'company');
  await page.goto('/companies/');
  await page.getByText(company.name, { exact: true }).first().click();
  await expect(page).toHaveURL(new RegExp(`/companies/detail/\\?id=${id}$`));
  await expect(page.getByText(company.name, { exact: true }).first()).toBeVisible();
  await page.reload();
  await expect(page.getByText(company.name, { exact: true }).first()).toBeVisible();
  expect(requests).toContain(`/companies/${id}`);
});

test('company detail opens directly on static hosting', async ({ page }) => {
  await mockSession(page, 'company');
  const response = await page.goto(`/companies/detail/?id=${id}`);
  expect(response?.status()).toBe(200);
  await expect(page.getByText(company.name, { exact: true }).first()).toBeVisible();
});
