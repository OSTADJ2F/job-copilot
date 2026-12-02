// URL patterns that mark a page as a job posting (or a results page showing one).
export const POSTING_PATTERNS: RegExp[] = [
  /linkedin\.com\/jobs\/view\//i,
  /linkedin\.com\/.*[?&]currentJobId=/i,
  /indeed\.[a-z.]+\/viewjob/i,
  /indeed\.[a-z.]+\/.*[?&]vjk=/i,
  /glassdoor\.[a-z.]+\/job-listing\//i,
  /glassdoor\.[a-z.]+\/.*[?&]jl=/i,
  /boards\.greenhouse\.io/i,
  /job-boards\.greenhouse\.io/i,
  /jobs\.lever\.co/i,
  /jobs\.ashbyhq\.com/i,
  /myworkdayjobs\.com/i,
  /icims\.com\/jobs/i,
  /jobs\.smartrecruiters\.com/i,
];

// URL patterns that mark an application page.
export const APPLY_PATTERNS: RegExp[] = [
  /\/apply/i,
  /\/application/i,
  /smartapply\.indeed\.com/i,
  /linkedin\.com\/.*(openSDUIApplyFlow=true|#.*easy[-_]?apply)/i,
  /myworkdayjobs\.com\/.*\/apply\//i,
];
