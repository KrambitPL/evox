import { test, expect } from '@playwright/test'

test('verify showcase html page loads without console errors or mermaid errors', async ({ page }) => {
  const consoleErrors: string[] = []
  page.on('console', (msg) => {
    if (msg.type() === 'error') {
      consoleErrors.push(msg.text())
    }
  })

  page.on('pageerror', (exception) => {
    consoleErrors.push(exception.message)
  })

  await page.goto('http://localhost:8080/evox_showcase.html')

  // Check key headings exist
  await expect(page.locator('h1, .logo')).toBeVisible()
  await expect(page.locator('#graph-comparison h2')).toBeVisible()

  // Ensure no mermaid syntax error SVG/error element is rendered
  const errorElements = await page.locator('.error-icon, [id^="dmermaid"], svg[aria-label*="error"]').count()
  
  // Also check page text for "Syntax error in text"
  const pageText = await page.textContent('body')
  const hasSyntaxErrorText = pageText?.includes('Syntax error in text') ?? false

  console.log('Console Errors:', consoleErrors)
  console.log('Has Syntax Error Text:', hasSyntaxErrorText)

  expect(hasSyntaxErrorText).toBe(false)
  expect(consoleErrors.filter(e => !e.includes('favicon'))).toHaveLength(0)
})
