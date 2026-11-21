import { defineConfig } from "@playwright/test";

// The tests answer /api themselves (page.route), so only Vite runs. Locally they
// use the installed Chrome; CI installs Playwright's Chromium.
export default defineConfig({
  testDir: "tests",
  fullyParallel: true,
  use: {
    baseURL: "http://127.0.0.1:5173",
    channel: process.env.CI ? undefined : "chrome",
    // The interface follows the browser's language; the tests read Lithuanian
    // unless they switch.
    locale: "lt-LT",
  },
  webServer: {
    command: "npm run dev",
    url: "http://127.0.0.1:5173",
    reuseExistingServer: !process.env.CI,
  },
});
