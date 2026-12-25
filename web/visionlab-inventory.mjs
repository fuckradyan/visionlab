// Collect the packages actually installed by the frozen Linux build, including nested versions.
import { existsSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const rows = new Map();
const notices = new Map();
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
      let license = Array.isArray(value) ? value.map(l => l.type ?? l).join(" OR ") : value?.type ?? value;
      if (!pkg.name || !pkg.version) throw Error(manifest);
      for (const file of readdirSync(path, { withFileTypes: true })) {
        if (!file.isFile() || !/^(mit-license|licen[cs]es?|notice|copying|copyright|third[-_]party[-_]notices)([.-].*)?$/i.test(file.name)) continue;
        const text = readFileSync(join(path, file.name), "utf8");
        if (!license && file.name === "MIT-LICENSE" && text.includes("Permission is hereby granted, free of charge")) {
          license = "MIT";
        }
        const item = { name: pkg.name, version: pkg.version, file: file.name, text };
        notices.set(JSON.stringify(item), item);
      }
      rows.set(pkg.name + "@" + pkg.version, { name: pkg.name, version: pkg.version, license: license || "UNKNOWN" });
    }
    if (existsSync(join(path, "node_modules"))) visit(join(path, "node_modules"));
  }
}
visit("node_modules");
writeFileSync("/tmp/frontend-notices.json", JSON.stringify([...notices.values()].sort((a, b) =>
  a.name.localeCompare(b.name) || a.version.localeCompare(b.version) || a.file.localeCompare(b.file)), null, 2));
if (![...rows.values()].some(p => p.name === "react")) throw Error("No React in inventory");
writeFileSync("/tmp/frontend.json", JSON.stringify([...rows.values()].sort((a,b) =>
  a.name.localeCompare(b.name) || a.version.localeCompare(b.version)), null, 2));
