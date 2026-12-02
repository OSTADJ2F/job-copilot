/*
 * Which site a URL belongs to, to tell one company's pages from another's (a top-frame navigation to another site is
 * another application). On a shared ATS host every company has its own path, so the site is the host and the first
 * path segment (Greenhouse's embed names the company in `for=`); a subdomain-per-tenant host (Workday, iCIMS) is its
 * own site; anything else is its registrable domain, with a short list of two-label public suffixes (co.uk, com.au...).
 */

const SHARED_ATS = new Set(["boards.greenhouse.io", "job-boards.greenhouse.io", "jobs.lever.co", "jobs.ashbyhq.com",
  "apply.workable.com", "jobs.smartrecruiters.com", "jobs.jobvite.com"]);
const TENANT_HOSTS = ["myworkdayjobs.com", "icims.com"];
const SUFFIXES = new Set(["co.uk", "org.uk", "ac.uk", "gov.uk", "com.au", "net.au", "org.au", "co.nz", "co.jp", "co.in",
  "com.br", "gc.ca", "qc.ca", "on.ca", "bc.ca", "ab.ca"]);
const IPV4 = /^\d{1,3}(\.\d{1,3}){3}$/;

/** A URL's site; empty for one without a host. */
export function siteOf(url: string): string {
  let u: URL;
  try { u = new URL(url); } catch { return ""; }
  const host = u.hostname.toLowerCase().replace(/\.$/, "");
  if (!host) return "";
  if (SHARED_ATS.has(host)) {
    const first = u.pathname.split("/").filter(Boolean)[0]?.toLowerCase();
    const slug = first === "embed" ? u.searchParams.get("for")?.toLowerCase() || first : first;
    return slug ? `${host}/${slug}` : host;
  }
  if (TENANT_HOSTS.some((t) => host === t || host.endsWith(`.${t}`)) || IPV4.test(host) || host.startsWith("[")) return host;
  const labels = host.split(".");
  const n = labels.length >= 3 && SUFFIXES.has(labels.slice(-2).join(".")) ? 3 : 2;
  return labels.slice(-n).join(".");
}
