/** Display names for the SEC-01 roles the API reports in GET /me. */
const ROLE_LABELS: Record<string, string> = {
  analyst: "Analyst",
  reviewer_lead: "Reviewer/Lead",
  auditor_dpo: "Auditor/DPO",
  admin: "Admin",
}

export function roleLabel(role: string): string {
  return ROLE_LABELS[role] ?? role
}
