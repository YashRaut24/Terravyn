import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  timeout: 45_000,
  expect: {
    timeout: 15_000,
  },
  fullyParallel: false,
  retries: process.env.CI ? 1 : 0,
  use: {
    baseURL: "http://127.0.0.1:5173",
    trace: "on-first-retry",
  },
  webServer: [
    {
      command: process.env.E2E_PYTHON
        ? `${process.env.E2E_PYTHON} e2e/mock_api.py`
        : process.platform === "win32"
          ? "..\\backend\\.venv\\Scripts\\python.exe e2e/mock_api.py"
          : "python e2e/mock_api.py",
      url: "http://127.0.0.1:8000/health/live",
      cwd: ".",
      env: {
        ...process.env,
        PYTHONPATH: "..",
      },
      reuseExistingServer: !process.env.CI,
      timeout: 30_000,
    },
    {
      command: "npm run dev -- --host 127.0.0.1 --port 5173",
      url: "http://127.0.0.1:5173",
      reuseExistingServer: !process.env.CI,
      timeout: 30_000,
    },
  ],
});
