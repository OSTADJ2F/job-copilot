import type { Field } from "../shared/types";
import { RESUME } from "./resume-fields";

/*
 * Which field is the cover letter (used by cover.ts and the application session). Never the résumé field: that one
 * skips anything labelled cover letter alone (resume-fields.ts), and a file field labelled both is the résumé's.
 */

const COVER = /cover\s*letter/i;

/** A file or textarea field (a contenteditable counts as a textarea) whose label names a cover letter; a file field
 *  whose label names a résumé too ("Resume/CV or Cover Letter") is the résumé field. */
export function isCoverField(f: Field): boolean {
  if (f.kind === "file") return COVER.test(f.label) && !RESUME.test(f.label);
  return (f.kind === "textarea" || f.kind === "contenteditable") && COVER.test(f.label);
}

/** Every cover letter field of the form: text fields first (the text goes in as it is), then file fields (the PDF). */
export function coverFieldsOf(fields: Field[]): Field[] {
  const covers = fields.filter(isCoverField);
  return [...covers.filter((f) => f.kind !== "file"), ...covers.filter((f) => f.kind === "file")];
}

/** The form's first cover letter field (see coverFieldsOf). */
export const coverFieldOf = (fields: Field[]): Field | undefined => coverFieldsOf(fields)[0];
