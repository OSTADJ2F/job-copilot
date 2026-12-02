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

/** The form's cover letter field: a textarea if there is one (the text goes in as it is), else a file field. */
export function coverFieldOf(fields: Field[]): Field | undefined {
  const covers = fields.filter(isCoverField);
  return covers.find((f) => f.kind !== "file") ?? covers[0];
}
