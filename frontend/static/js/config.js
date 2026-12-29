// USE_MOCK true  = fake server in the browser (works without Member 1's backend)
// USE_MOCK false = real APIs. Then open the pages through Django, not the test server.
const CONFIG = {
  USE_MOCK: false,
  API_BASE: "", // empty = same website as the page

  // From contracts/API_CONTRACT.md. {id} is replaced by the scan or batch number.
  PATHS: {
    // Login and sign up
    signup: "/api/auth/signup/",
    signin: "/api/auth/signin/",
    me: "/api/auth/me/",

    // Scans
    upload: "/api/scans/",
    scans: "/api/scans/",
    myScans: "/api/scans/",
    scan: "/api/scans/{id}/",
    scanStatus: "/api/scans/{id}/",
    scanResult: "/api/scans/{id}/",

    // Report and alternatives
    report: "/api/scans/{id}/report/",
    alternatives: "/api/scans/{id}/alternatives/",

    // Inspector
    inspectorBatches: "/api/inspector/batches/",
    inspectorBatch: "/api/inspector/batches/{id}/",
    inspectorMyScans: "/api/inspector/scans/?scope=mine",
    inspectorAllScans: "/api/inspector/scans/?scope=all",
    inspectorReview: "/api/inspector/scans/{id}/review/",
    inspectorCustomerScans: "/api/inspector/customer-scans/",
    inspectorSummary: "/api/inspector/summary/",
    inspectorReport: "/api/inspector/report/",

    // Comments and name correction (the owner of a scan)
    scanComment: "/api/scans/{id}/comment/",
    scanName: "/api/scans/{id}/name/",
    clearHistory: "/api/scans/clear/",

    // Admin
    adminRules: "/api/admin/rules/",
    adminRule: "/api/admin/rules/{id}/",
    adminHistory: "/api/admin/history/",
    adminStats: "/api/admin/stats/"
  },

  // Page addresses. Ask Member 1 for the real Django page URLs, then change ONLY these lines.
  PAGES: {
    signin: "/app/signin/",
    upload: "/app/upload/",
    progress: "/app/progress/",
    result: "/app/result/",
    history: "/app/history/",
    inspector: "/app/inspector/",
    inspector_mine: "/app/inspector_mine/",
    inspector_all: "/app/inspector_all/",
    admin_rules: "/app/admin_rules/",
    admin_history: "/app/admin_history/",
    admin_stats: "/app/admin_stats/"
  }
};