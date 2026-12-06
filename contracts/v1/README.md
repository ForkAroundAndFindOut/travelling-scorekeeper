# Shared contract v1

The implementation design and ownership are in [shared-contracts.md](../../docs/implementation/shared-contracts.md).
Python domain adapters can import the named boundary models from `contracts.v1.models`.
Serialize JSON with `model_dump(mode="json", by_alias=True)`. The v1 package checks cross-field
constraints such as terminal selection and directed estimate completeness that TypeScript types
alone cannot express.

- `schema.json` contains the Draft 2020-12 wire definitions.
- `openapi.json` describes the initial typed integration endpoints. Domain routers add their
  concrete operations and response codes as they are integrated.
- `types.ts` contains the TypeScript bindings.
- `fixtures.json` contains fabricated examples only. The three corridor candidates intentionally
  share a start time and have separate terminal locations. This catalog is a test input.
- `presets.json` freezes the prototype comparison defaults from W8.

Regenerate with `python -m contracts.v1.generate` and `python -m contracts.v1.fixtures`.
Run the Python checks with `python -m pytest -q tests/contract`.
Run the TypeScript schema checks with `npm --prefix apps/web run test:contracts`.
