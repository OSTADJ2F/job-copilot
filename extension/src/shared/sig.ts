import type { Category } from "./settings";
import type { Field } from "./types";

/** An option or box the extension never chooses: consent is the user's alone. */
export const CONSENT = /agree|consent|terms|privacy|acknowledge|certify/i;

const norm = (s: string | undefined): string => (s ?? "").toLowerCase().replace(/\s+/g, " ").trim();

/**
 * Each field with its signature (spec §5.2): kind, label, section, its place among fields of the same kind, label and
 * section (in the order given), and the options of a select, radio or checkbox group (a combobox's options are not
 * readable without opening it, so they are left out). A field re-rendered with a new ID keeps its signature.
 */
export function withSigs(fields: Field[]): { field: Field; sig: string }[] {
  const seen = new Map<string, number>();
  return fields.map((field) => {
    const base = JSON.stringify([field.kind, norm(field.label), norm(field.section)]);
    const ordinal = seen.get(base) ?? 0;
    seen.set(base, ordinal + 1);
    const options = field.kind === "combobox" ? [] : (field.options ?? []);
    return { field, sig: JSON.stringify([field.kind, norm(field.label), norm(field.section), ordinal, options]) };
  });
}

const PATTERNS: [Exclude<Category, "document" | "question" | "other">, RegExp][] = [
  ["consent", CONSENT],
  ["eeo", /gender|\brace\b|ethnic|veteran|disabilit|pronoun|sexual orientation|lgbt|hispanic|latin[ox]|indigenous|aboriginal|visible minorit/i],
  ["salary", /salary|compensation|pay expectation|\b(hourly )?rate\b/i],
  ["work_auth", /authori[sz]ed|sponsor|\bvisa\b|work permit|citizen|legally/i],
  ["contact", /name|e-?mail|phone|mobile|address|\bcity\b|province|\bstate\b|postal|\bzip\b|country|linkedin|github|website|portfolio/i],
  ["education", /school|universit|college|degree|graduat|\bgpa\b|field of study|major/i],
  ["experience", /employer|company|job title|years of experience|start date|end date/i],
];

function byText(text: string | undefined): Category | null {
  if (!text) return null;
  for (const [cat, re] of PATTERNS) if (re.test(text)) return cat;
  return null;
}

/** What kind of question a field asks, by its label (then its section), before any plan says so. */
export function categoryOf(f: Field): Category {
  const fromLabel = byText(f.label);
  if (fromLabel === "consent") return "consent";
  if (f.kind === "file") return "document";
  if (fromLabel) return fromLabel;
  if (f.kind === "textarea" || f.kind === "contenteditable" || /\?\s*\*?\s*$/.test(f.label)) return "question";
  return byText(f.section) ?? "other";
}
