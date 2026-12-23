// Collect the packages actually installed by the frozen Linux build, including nested versions.
import { existsSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const rows = new Map();
function visit(dir, scope = false) {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    if (!entry.isDirectory() || entry.name.startsWith(".")) continue;
    const path = join(dir, entry.name);
    if (!scope && entry.name.startsWith("@")) {
      visit(path, true);
      continue;
    }
    const manifest = join(path, "package.json");
    if (existsSync(manifest)) {
      const pkg = JSON.parse(readFileSync(manifest, "utf8"));
      const value = pkg.license ?? pkg.licenses;
      const license = Array.isArray(value) ? value.map(l => l.type ?? l).join(" OR ") : value?.type ?? value;
      if (!pkg.name || !pkg.version) throw Error(manifest);
      rows.set(pkg.name + "@" + pkg.version, { name: pkg.name, version: pkg.version, license: license || "UNKNOWN" });
    }
    if (existsSync(join(path, "node_modules"))) visit(join(path, "node_modules"));
  }
}
visit("node_modules");
if (![...rows.values()].some(p => p.name === "react")) throw Error("No React in inventory");
writeFileSync("/tmp/frontend.json", JSON.stringify([...rows.values()].sort((a,b) =>
  a.name.localeCompare(b.name) || a.version.localeCompare(b.version)), null, 2));
