import { defineConfig } from "@playwright/test";
import { WELCOME_VIDEO } from "./src/welcome";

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
    // A returning visitor: the welcome video would cover the start page.
    storageState: {
      cookies: [],
      origins: [{ origin: "http://127.0.0.1:5173", localStorage: [{ name: "welcome-video", value: WELCOME_VIDEO }] }],
    },
  },
  webServer: {
    command: "npm run dev",
    url: "http://127.0.0.1:5173",
    reuseExistingServer: !process.env.CI,
  },
});
