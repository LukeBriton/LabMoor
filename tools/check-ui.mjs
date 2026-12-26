/** Validate native modules and the self-contained static asset graph before wheel packaging. */
import assert from "node:assert/strict";
import {readFileSync, readdirSync} from "node:fs";
import {resolve} from "node:path";
import {spawnSync} from "node:child_process";

const folder = resolve("src/labmoor/workbench/static");
const files = readdirSync(folder);
const text = file => readFileSync(resolve(folder,file), "utf8");
const visited = new Set();
function visit(file) {
  if (visited.has(file)) return;
  assert(files.includes(file) && /^[a-z]+\.js$/.test(file), "Unexpected module");
  visited.add(file);
  const source = text(file);
  assert.equal(spawnSync(process.execPath, ["--check", resolve(folder,file)]).status, 0);
  assert(!source.match(/document\.write|eval\(|new Function|insertAdjacentHTML|outerHTML/));
  if (file !== "common.js") assert(!source.includes(".innerHTML"));
  if (file !== "api.js") assert(!source.includes("fetch("));
  for (const match of source.matchAll(/from\s+["']\.\/([^"']+)["']/g)) visit(match[1]);
}
visit("app.js");
visit("controller.js");
for (const asset of ["styles.css","mark.svg","app.js"]) {
  assert(text("index.html").includes('"/'+asset+'"'));
  visited.add(asset);
}
visited.add("index.html");
assert.deepEqual([...visited].sort(),files.sort());
assert(!/\bon\w+=|<iframe|<object|<base|https?:\/\//i.test(text("index.html")));
assert(!/@import|url\(/i.test(text("styles.css")));
assert(!/<script|href|foreignObject/i.test(text("mark.svg")));
console.log("Checked %d local wheel assets and the module graph.", files.length);
