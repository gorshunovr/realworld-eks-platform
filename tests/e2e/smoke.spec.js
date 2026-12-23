// Selectors follow https://github.com/realworld-apps/realworld/tree/main/specs/e2e
import { expect, test } from '@playwright/test';
import { randomBytes } from 'node:crypto';

test('register, log in, publish, comment, log out', async ({ page }) => {
  const id = `${Date.now().toString(36)}${randomBytes(3).toString('hex')}`;
  const user = { name: `smoke${id}`, email: `smoke${id}@example.com`, password: randomBytes(12).toString('hex') };
  const title = `Smoke article ${id}`;
  const comment = `Smoke comment ${id}`;
  const profileLink = page.locator(`nav a[href="/profile/${user.name}"]`);
  const logout = async () => {
    await page.click('a[href="/settings"]');
    await page.click('button:has-text("Or click here to logout")');
    await expect(page.locator('a[href="/login"]')).toBeVisible();
  };

  await test.step('register', async () => {
    await page.goto('/register');
    await page.fill('input[name="username"]', user.name);
    await page.fill('input[name="email"]', user.email);
    await page.fill('input[name="password"]', user.password);
    await page.click('button[type="submit"]');
    await expect(profileLink).toBeVisible();
    await logout();
  });

  await test.step('log in', async () => {
    await page.goto('/login');
    await page.fill('input[name="email"]', user.email);
    await page.fill('input[name="password"]', user.password);
    await page.click('button[type="submit"]');
    await expect(profileLink).toBeVisible();
  });

  await test.step('publish an article and see it', async () => {
    await page.click('a[href="/editor"]');
    await page.fill('input[name="title"]', title);
    await page.fill('input[name="description"]', 'Written by the smoke test');
    await page.fill('textarea[name="body"]', `Body of ${id}`);
    await page.click('button:has-text("Publish Article")');
    await expect(page).toHaveURL(/\/article\/.+/);
    await expect(page.locator('h1')).toHaveText(title);
    const url = page.url();
    await page.goto(`/profile/${user.name}`);
    await expect(page.locator('.article-preview h1', { hasText: title })).toBeVisible();
    await page.goto(url);
  });

  await test.step('comment', async () => {
    await page.fill('textarea[placeholder="Write a comment..."]', comment);
    await page.click('button:has-text("Post Comment")');
    await expect(page.locator('.card:not(.comment-form) .card-text', { hasText: comment })).toBeVisible();
  });

  await test.step('clean up and log out', async () => {
    await page.click('button:has-text("Delete Article") >> nth=0');
    await expect(page).not.toHaveURL(/\/article\//);
    await logout();
  });
});
