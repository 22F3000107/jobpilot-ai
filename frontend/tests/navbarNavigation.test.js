import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const appPath = new URL("../src/App.vue", import.meta.url);
const navbarPath = new URL("../src/components/Navbar.vue", import.meta.url);

test("Find Jobs emits a distinct navigation action and scrolls to the dashboard search section", async () => {
  const [appSource, navbarSource] = await Promise.all([
    readFile(appPath, "utf8"),
    readFile(navbarPath, "utf8"),
  ]);

  assert.match(
    navbarSource,
    /@click="\$emit\('navigate', 'find-jobs'\)"\s*>\s*Find Jobs/,
  );
  assert.match(appSource, /import\s*\{[^}]*nextTick[^}]*\}\s*from\s*"vue"/);
  assert.match(
    appSource,
    /<section\s+id="job-search-section"\s+class="mb-5">/,
  );
  assert.match(
    appSource,
    /async function handleNavigate\(page\)\s*\{\s*if \(page === "find-jobs"\)\s*\{\s*activePage\.value = "dashboard";\s*await nextTick\(\);\s*document\.getElementById\("job-search-section"\)\?\.scrollIntoView\(\{\s*behavior: "smooth",\s*block: "start",\s*\}\);\s*return;/,
  );
});
