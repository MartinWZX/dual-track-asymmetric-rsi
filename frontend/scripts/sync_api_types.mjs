import fs from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import openapiTS, { astToString } from "openapi-typescript";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const FRONTEND_ROOT = path.resolve(__dirname, "..");
const OPENAPI_PATH = path.resolve(FRONTEND_ROOT, "..", "docs", "openapi.json");
const OUT_PATH = path.resolve(FRONTEND_ROOT, "src", "api", "generated", "schema.d.ts");

const BANNER = [
  "/**",
  " * This file is auto-generated from docs/openapi.json via scripts/sync_api_types.mjs.",
  " * Do NOT edit manually; run `npm run gen:api` after OpenAPI changes.",
  " */",
  "",
].join("\n");

function normalizeLf(text) {
  return text.replace(/\r\n/g, "\n").replace(/\r/g, "\n");
}

async function generateSchemaString() {
  if (!fs.existsSync(OPENAPI_PATH)) {
    throw new Error(`OpenAPI spec not found: ${OPENAPI_PATH}`);
  }
  const ast = await openapiTS(pathToFileURL(OPENAPI_PATH));
  const raw = astToString(ast);
  const normalized = normalizeLf(BANNER + raw);
  return normalized.endsWith("\n") ? normalized : `${normalized}\n`;
}

async function main() {
  const isCheck = process.argv.includes("--check");
  const expected = await generateSchemaString();

  if (isCheck) {
    if (!fs.existsSync(OUT_PATH)) {
      console.error(`Generated schema missing at ${OUT_PATH}. Run \`npm run gen:api\`.`);
      process.exit(1);
    }
    const actual = normalizeLf(fs.readFileSync(OUT_PATH, "utf-8"));
    if (actual !== expected) {
      console.error(
        `OpenAPI TypeScript schema drift detected at ${OUT_PATH}. Run \`npm run gen:api\`.`
      );
      process.exit(1);
    }
    console.log("OpenAPI TypeScript schema is up to date.");
    return;
  }

  fs.mkdirSync(path.dirname(OUT_PATH), { recursive: true });
  fs.writeFileSync(OUT_PATH, expected, { encoding: "utf-8" });
  console.log(`Generated ${path.relative(FRONTEND_ROOT, OUT_PATH)} from docs/openapi.json`);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
