// Vercel build: copy static files to dist/, emit home + 3 fruit pages, fill Supabase URL + anon key in common.js.
const fs = require("fs");
const { SUPABASE_URL, SUPABASE_ANON_KEY } = process.env;
if (!SUPABASE_URL || !SUPABASE_ANON_KEY) {
  console.error("Set SUPABASE_URL and SUPABASE_ANON_KEY in Vercel env");
  process.exit(1);
}

fs.mkdirSync("dist", { recursive: true });
for (const f of ["art.js", "spore_watch.css"]) fs.copyFileSync(f, "dist/" + f);

fs.writeFileSync(
  "dist/common.js",
  fs
    .readFileSync("common.js", "utf8")
    .replace(/__SUPABASE_URL__/g, SUPABASE_URL.trim().replace(/\/$/, ""))
    .replace(/__SUPABASE_ANON_KEY__/g, SUPABASE_ANON_KEY.trim())
);

fs.copyFileSync("index.src.html", "dist/index.html");

const tpl = fs.readFileSync("entity.src.html", "utf8");
for (const entity of ["banana", "tomato", "egg"]) {
  fs.writeFileSync(`dist/${entity}.html`, tpl.replace(/__ENTITY__/g, entity));
}

// Self-check: ensure no __...__ placeholders remain in dist/
const leftovers = [];
for (const file of fs.readdirSync("dist")) {
  if (!/\.(html|js|css)$/.test(file)) continue;
  const text = fs.readFileSync("dist/" + file, "utf8");
  const matches = text.match(/__[A-Z0-9_]+__/g);
  if (matches) leftovers.push(`${file}: ${[...new Set(matches)].join(", ")}`);
}
if (leftovers.length) {
  console.error("Unreplaced placeholders in dist/:\n" + leftovers.join("\n"));
  process.exit(1);
}
console.log("Built dist/: index.html, banana.html, tomato.html, egg.html, common.js, art.js, spore_watch.css");
