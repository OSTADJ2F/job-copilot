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

// URL patterns that mark an application page (a whole path segment, so /applying-tips is not one).
export const APPLY_PATTERNS: RegExp[] = [
  /\/apply(?:[/?#]|$)/i,
  /\/application(?:[/?#]|$)/i,
  /myworkdayjobs\.com\/.*\/apply\//i,
];

// Job boards' own sites. Their search and posting pages hold fields that are never an application, so there
// only the boards' apply flows count: these URLs, and LinkedIn's Easy Apply dialog (found in the page).
export const BOARD_HOSTS = /(^|\.)(linkedin|indeed|glassdoor)\.[a-z.]+$/i;
export const BOARD_APPLY_PATTERNS: RegExp[] = [
  /^https?:\/\/smartapply\.indeed\.com\//i,
];
