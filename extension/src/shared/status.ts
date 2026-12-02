/** Job statuses (the helper's): where the panel offers Mark applied, and where an application is done. */
export const OPEN_STATUSES: readonly string[] = ["saved", "applying"];
export const APPLIED_STATUSES: readonly string[] = ["applied", "interview", "rejected", "offer", "ghosted"];
/** The outcomes a job can move to from each status (db.py's ALLOWED, limited to db.OUTCOMES); none for the rest. */
export const OUTCOME_MOVES: Readonly<Record<string, readonly string[]>> = {
  applied: ["interview", "rejected", "offer", "ghosted"],
  interview: ["offer", "rejected", "ghosted"],
  ghosted: ["interview", "rejected", "offer"],
};
