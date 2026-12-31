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
  return {
    jobs,
    page: 1,
    per_page: 20,
    total: jobs.length,
    total_pages: jobs.length > 0 ? 1 : 0,
    stats: {
      open_count: jobs.length,
      closing_this_week: jobs.filter(
        (job) => job.days_remaining !== null && job.days_remaining <= 7
      ).length,
      last_synced_at: SYNCED_AT,
    },
    facets: {
      track: { core: jobs.length },
      eligibility: { africa_based: jobs.length },
      location_type: { africa_remote: jobs.length, africa_onsite: jobs.length },
      role_type: { "DevOps Engineer": 1, SRE: 1 },
    },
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
