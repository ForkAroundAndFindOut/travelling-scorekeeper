import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import Ajv2020 from 'ajv/dist/2020.js';
import addFormats from 'ajv-formats';
import type { AssignmentRef, CatalogCoverage, PlanInput, RoadEstimate } from '../../../contracts/v1/types.ts';

const path = new URL('../../../contracts/v1/', import.meta.url);
const schema = JSON.parse(readFileSync(new URL('schema.json', path), 'utf8'));
const fixture = JSON.parse(readFileSync(new URL('fixtures.json', path), 'utf8'));
const ajv = new Ajv2020();
addFormats(ajv);
assert.equal(fixture.synthetic, true);

for (const { model, data, name } of fixture.cases) {
  const validate = ajv.compile({ ...schema, $ref: `#/$defs/${model}` });
  assert.equal(validate(data), true, `${name} ${ajv.errorsText(validate.errors)}`);
}

const plan: PlanInput = fixture.cases.find(({ name }: { name: string }) => name === 'terminal-plan').data;
const final: AssignmentRef | null = plan.selections.finalRef;
assert.equal(final?.eventId, 'game-west');
const coverage: CatalogCoverage = fixture.cases.find(({ name }: { name: string }) => name === 'unknown-coverage').data;
assert.equal(coverage.publishedCount, null);
const road: RoadEstimate = fixture.cases.find(({ name }: { name: string }) => name === 'missing-road').data;
assert.equal(road.durationSeconds, null);
console.log(`Validated ${fixture.cases.length} synthetic v1 cases`);
