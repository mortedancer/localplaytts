/**
 * Generate TypeScript types from the published OpenAPI contract
 * at /workspace/drama/docs/openapi.json. No extra npm dependency.
 */
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..');
const openapiPath = resolve(root, 'docs', 'openapi.json');
const outPath = resolve(root, 'web', 'src', 'types', 'api.generated.ts');

if (!existsSync(openapiPath)) {
  console.log('openapi.json is not published yet — skipping type generation');
  process.exit(0);
}

const spec = JSON.parse(readFileSync(openapiPath, 'utf8'));

function tsType(schema, schemas) {
  if (!schema) return 'unknown';
  if (schema.$ref) {
    const name = String(schema.$ref).split('/').pop();
    return name || 'unknown';
  }
  if (schema.anyOf || schema.oneOf) {
    const parts = (schema.anyOf || schema.oneOf).map((s) => tsType(s, schemas));
    // Optional/nullable often arrives as anyOf: [T, null]
    const uniq = [...new Set(parts)];
    return uniq.join(' | ') || 'unknown';
  }
  if (schema.allOf) {
    return schema.allOf.map((s) => tsType(s, schemas)).join(' & ') || 'unknown';
  }
  const typ = schema.type;
  if (typ === 'string') {
    if (Array.isArray(schema.enum) && schema.enum.every((x) => typeof x === 'string')) {
      return schema.enum.map((x) => JSON.stringify(x)).join(' | ');
    }
    return 'string';
  }
  if (typ === 'integer' || typ === 'number') return 'number';
  if (typ === 'boolean') return 'boolean';
  if (typ === 'array') return `Array<${tsType(schema.items, schemas)}>`;
  if (typ === 'object' || schema.properties) {
    const props = schema.properties || {};
    const req = new Set(schema.required || []);
    const fields = Object.entries(props).map(([k, v]) => {
      const opt = req.has(k) ? '' : '?';
      return `  ${JSON.stringify(k)}${opt}: ${tsType(v, schemas)};`;
    });
    if (schema.additionalProperties) {
      const v = schema.additionalProperties === true ? 'unknown' : tsType(schema.additionalProperties, schemas);
      fields.push(`  [key: string]: ${v};`);
    }
    return fields.length ? `{\n${fields.join('\n')}\n}` : 'Record<string, unknown>';
  }
  if (typ === 'null') return 'null';
  return 'unknown';
}

const schemas = spec.components?.schemas || {};
const lines = [];
lines.push('/** Auto-generated from docs/openapi.json by `npm run gen:api`. Do not edit by hand. */');
lines.push('/* eslint-disable */');
lines.push('');
for (const [name, schema] of Object.entries(schemas)) {
  const safe = String(name).replace(/[^A-Za-z0-9_]/g, '_');
  lines.push(`export interface ${safe} ${tsType({ ...schema, type: 'object', properties: schema.properties, required: schema.required, additionalProperties: schema.additionalProperties }, schemas)}`);
  lines.push('');
}

const paths = Object.keys(spec.paths || {});
lines.push('export const OPENAPI_PATHS = [');
for (const p of paths.sort()) lines.push(`  ${JSON.stringify(p)},`);
lines.push('] as const;');
lines.push('');
lines.push(`export const OPENAPI_TITLE = ${JSON.stringify(spec.info?.title ?? '')};`);
lines.push(`export const OPENAPI_VERSION = ${JSON.stringify(spec.info?.version ?? '')};`);
lines.push('');

mkdirSync(dirname(outPath), { recursive: true });
writeFileSync(outPath, lines.join('\n'), 'utf8');
console.log(`Wrote ${outPath} (${paths.length} paths, ${Object.keys(schemas).length} schemas)`);
