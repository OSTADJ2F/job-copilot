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
  /apply\.workable\.com\/[^/]+\/j\//i,
  /\.bamboohr\.com\/careers\/\d/i,
  /\.recruitee\.com\/o\//i,
  /jobs\.jobvite\.com\/[^/]+\/job\//i,
  /\.breezy\.hr\/p\//i,
  /\.teamtailor\.com\/jobs\/\d/i,
  /jobbank\.gc\.ca\/jobsearch\/jobposting\//i,
  /wellfound\.com\/jobs\/\d/i,
  /ats\.rippling\.com\/[^/]+\/jobs\//i,
  /\.pinpointhq\.com\/[^?]*postings\//i,
  /dayforcehcm\.com\/.*\/jobs\/\d/i,
  /\.taleo\.net\/careersection\/.*jobdetail/i,
];
// Any other site: the page's own text decides (detect.ts, looksLikePosting).

// What a job board shows once a posting is on the page. Its results page changes the URL at once and fills the
// detail pane in afterwards (Indeed shows an empty placeholder for about 0.3 s, longer on a slow network), so the
// page is read only once this is shown. Indeed: the data-testid of the job view's description heading, the same on
// /viewjob and in the results page's pane (seen live 2026-12-03); #jobDescriptionText on its older markup.
export const POSTING_SHOWN: { host: RegExp; selector: string }[] = [
  { host: /(^|\.)indeed\.[a-z.]+$/i, selector: '[data-testid="vj-job-description-heading"], #jobDescriptionText' },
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

// Workday's "Autofill with Resume" first step: Workday reads the résumé picked there and fills the later steps
// from it, so the tailored one should be attached before the user continues. Workday marks its parts with
// data-automation-id: the step's container is "autofillWithResume", and the drop zone's "Select files" button
// inside it is "select-files". Taken from Workday's markup as commonly seen, not from documentation; the live
// check against a real Workday tenant confirms it.
export const WORKDAY_AUTOFILL = '[data-automation-id="autofillWithResume"] [data-automation-id="select-files"]';
