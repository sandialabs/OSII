import assert from "node:assert/strict";
import test from "node:test";
import { missingDatacardFields, safeDownloadName, valuesAtPath } from "../src/features/files/datacardPresentation.ts";

test("wildcard paths inspect list members", () => {
  const card = { discoverability: { authors: [{ person: { family_name: "Curie" } }] } };
  assert.deepEqual(valuesAtPath(card, "discoverability.authors[].person.family_name"), ["Curie"]);
});

test("missing fields are grouped as metadata or human review", () => {
  const card = {
    supports_discoverability: "Yes",
    supports_accessibility: "Yes",
    supports_interoperability: "No",
    supports_reusability: "No",
    supports_governed_use: "No",
    supports_ai_usability: "No",
    discoverability: { identification: { name: "Example" } },
  };
  const missing = missingDatacardFields(card);
  assert.ok(missing.some(field => field.path.includes("sensitivity") && field.review === "human"));
  assert.ok(missing.some(field => field.path.includes("dataset_summary") && field.review === "metadata"));
});

test("download names are filesystem-safe", () => {
  assert.equal(safeDownloadName("A card: 2026.json", "pdf"), "A-card-2026.pdf");
});

test("missing fields use specific schema categories", async () => {
  const { datacardFieldCategory } = await import("../src/features/files/datacardPresentation.ts");
  assert.deepEqual(
    datacardFieldCategory("discoverability.authors[].person.family_name"),
    { key: "discoverability.authors", label: "Authors" },
  );
  assert.deepEqual(
    datacardFieldCategory("discoverability.contact[].person.email"),
    { key: "discoverability.contact", label: "Contact" },
  );
  assert.deepEqual(
    datacardFieldCategory("interoperability.provenance.processing_steps"),
    { key: "interoperability.provenance", label: "Provenance" },
  );
});

test("JSON expansion commands explicitly expand or collapse every node", async () => {
  const { jsonNodeOpenForCommand } = await import(
    "../src/features/files/datacardExpansion.ts"
  );
  assert.equal(jsonNodeOpenForCommand({ version: 0, expanded: true }), true);
  assert.equal(jsonNodeOpenForCommand({ version: 1, expanded: false }), false);
});
