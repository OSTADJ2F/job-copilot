import type { Field } from "../shared/types";

/*
 * Which field is the cover letter (used by cover.ts and the application session). Never the résumé field: that one
 * skips anything labelled cover letter (resume-fields.ts).
 */

const COVER = /cover\s*letter/i;

/** A file or textarea field (a contenteditable counts as a textarea) whose label names a cover letter. */
export function isCoverField(f: Field): boolean {
  return (f.kind === "file" || f.kind === "textarea" || f.kind === "contenteditable") && COVER.test(f.label);
}

/** Every cover letter field of the form: text fields first (the text goes in as it is), then file fields (the PDF). */
export function coverFieldsOf(fields: Field[]): Field[] {
  const covers = fields.filter(isCoverField);
  return [...covers.filter((f) => f.kind !== "file"), ...covers.filter((f) => f.kind === "file")];
}

/** The form's first cover letter field (see coverFieldsOf). */
export const coverFieldOf = (fields: Field[]): Field | undefined => coverFieldsOf(fields)[0];
