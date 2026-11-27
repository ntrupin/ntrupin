// Commit the generated assets and manifest for Vercel's static builder.
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, readdirSync, unlinkSync, writeFileSync } from "node:fs";
import { basename, dirname, extname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "../static");
const output = resolve(root, "versioned");
const assets = [
  "css/site.css", "css/korean.css", "css/article.css",
  "js/korean.js", "js/article_toc.js", "js/sidenotes.js",
];
const manifest = {};

function writeIfChanged(path, data) {
  const bytes = Buffer.from(data);
  if (!existsSync(path) || !readFileSync(path).equals(bytes)) {
    writeFileSync(path, bytes);
  }
}

mkdirSync(output, { recursive: true });
for (const filename of assets) {
  const data = readFileSync(resolve(root, filename));
  const hash = createHash("sha256").update(data).digest("hex").slice(0, 16);
  const ext = extname(filename);
  const target = `versioned/${basename(filename, ext)}.${hash}${ext}`;
  writeIfChanged(resolve(root, target), data);
  manifest[filename] = target;
}

const current = new Set(Object.values(manifest));
for (const name of readdirSync(output)) {
  if (/\.[a-f0-9]{16}\.(css|js|woff2)$/.test(name) && !current.has(`versioned/${name}`)) {
    unlinkSync(resolve(output, name));
  }
}
writeIfChanged(resolve(root, "manifest.json"), `${JSON.stringify(manifest, null, 2)}\n`);
