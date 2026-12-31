// Contract-shaped fixtures for Playwright E2E and accessibility tests.
// Shapes follow docs/jobs-api-contract.md (v0.3).

import type { Job, JobsResponse } from "../../lib/jobsApi";

const POSTED_AT = "2026-12-30T08:00:00+00:00";
const SYNCED_AT = "2026-12-30T09:00:00+00:00";

export const sampleJobs: Job[] = [
  {
    id: 1,
    slug: "senior-devops-engineer-1",
    page_path: "/job/senior-devops-engineer-1",
    apply_path: "/job/out/1",
    is_affiliate: false,
    title: "Senior DevOps Engineer",
    company: "Safaricom",
    role_type: "DevOps Engineer",
    track: "core",
    location_type: "africa_onsite",
    location_detail: "Nairobi, Kenya",
    eligibility: "africa_based",
    eligibility_evidence: "Office in Kenya (location)",
    verified: true,
    salary_min: 350000,
    salary_max: 480000,
    salary_currency: "KES",
    salary_period: "monthly",
    tags: ["Kubernetes", "Terraform", "AWS"],
    source: "Employer",
    posted_at: POSTED_AT,
    closes_at: "2027-01-19T08:00:00+00:00",
    days_remaining: 20,
    is_featured: true,
    experience_level: "senior",
  },
  {
    id: 2,
    slug: "site-reliability-engineer-2",
    page_path: "/job/site-reliability-engineer-2",
    apply_path: "/job/out/2",
    is_affiliate: false,
    title: "Site Reliability Engineer",
    company: "Andela",
    role_type: "SRE",
    track: "core",
    location_type: "africa_remote",
    location_detail: "Remote, Africa",
    eligibility: "africa_based",
    eligibility_evidence: "Names Africa (location)",
    verified: true,
    salary_min: 4000,
    salary_max: 6500,
    salary_currency: "USD",
    salary_period: "monthly",
    tags: ["Go", "Prometheus", "GCP"],
    source: "Employer",
    posted_at: POSTED_AT,
    closes_at: "2027-01-02T08:00:00+00:00",
    days_remaining: 3,
    is_featured: false,
    experience_level: "senior",
  },
];

export function buildJobsResponse(overrides: Partial<JobsResponse> = {}): JobsResponse {
  const jobs = overrides.jobs ?? sampleJobs;
  const total = jobs.length;
  const per_page = overrides.per_page ?? 20;
  const total_pages = total > 0 ? Math.ceil(total / per_page) : 0;

  // Stats and facets describe ALL publicly visible open jobs, not the filtered result,
  // per docs/jobs-api-contract.md. They stay stable while the user filters.
  const stats = {
    open_count: sampleJobs.length,
    closing_this_week: sampleJobs.filter(
      (job) => job.days_remaining !== null && job.days_remaining <= 7
    ).length,
    last_synced_at: SYNCED_AT,
  };

  const facets = {
    track: { core: sampleJobs.length },
    eligibility: { africa_based: sampleJobs.length },
    location_type: { africa_remote: sampleJobs.length, africa_onsite: sampleJobs.length },
    role_type: { "DevOps Engineer": 1, SRE: 1 },
  };

  return {
    jobs,
    page: overrides.page ?? 1,
    per_page,
    total,
    total_pages,
    stats,
    facets,
    source_status: [
      {
        slug: "remotive",
        name: "Remotive",
        status: "ok",
        last_success_at: SYNCED_AT,
      },
      {
        slug: "weworkremotely",
        name: "We Work Remotely",
        status: "ok",
        last_success_at: SYNCED_AT,
      },
    ],
    ...overrides,
  };
}
