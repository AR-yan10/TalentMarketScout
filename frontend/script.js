const form = document.querySelector("#research-form");
const clarificationForm = document.querySelector("#clarification-form");
const submitButton = document.querySelector("#submit-button");
const notice = document.querySelector("#notice");
const dashboard = document.querySelector("#dashboard");
const clarificationCard = document.querySelector("#clarification-card");
const searchPlanCard = document.querySelector("#search-plan-card");

let pendingSessionId = null;
let pendingClarificationField = "location";
let currentBrief = null;
let currentPostings = [];
let currentMetrics = null;
const annualSalaryPeriods = new Set(["year", "yearly", "annual", "annually", "per year"]);
const currencyByCountry = {
  us: "USD",
  gb: "GBP",
  ca: "CAD",
  au: "AUD",
  de: "EUR",
  fr: "EUR",
  in: "INR",
};
const preferenceId = (() => {
  const saved = localStorage.getItem("scout-preference-id");
  if (saved) return saved;
  const created = crypto.randomUUID
    ? crypto.randomUUID()
    : "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (character) => {
        const random = Math.random() * 16 | 0;
        const value = character === "x" ? random : (random & 0x3) | 0x8;
        return value.toString(16);
      });
  localStorage.setItem("scout-preference-id", created);
  return created;
})();

async function loadCurrencyPreference() {
  try {
    const response = await fetch(`/api/preferences/${encodeURIComponent(preferenceId)}`);
    if (!response.ok) throw new Error("Could not load saved preferences.");
    const data = await response.json();
    const currencySelect = document.querySelector("#currency");
    currencySelect.value =
      data.currency || currencyByCountry[document.querySelector("#country").value] || "USD";
  } catch (error) {
    showNotice(error.message);
  }
}

function showSearchPlan(data) {
  const plan = data.search_plan || {};
  document.querySelector("#search-plan-question").textContent = data.question;
  document.querySelector("#plan-role").value = plan.role || "";
  document.querySelector("#plan-location").value = plan.location || "";
  document.querySelector("#plan-title-variants").value =
    (plan.title_variants || []).join(", ");
  document.querySelector("#plan-date-window").value = plan.posted_within_days ?? "";
  document.querySelector("#plan-target-count").value = plan.target_count || 50;
  document.querySelector("#currency").value = plan.currency || "USD";
  searchPlanCard.classList.remove("hidden");
  searchPlanCard.scrollIntoView({ behavior: "smooth", block: "center" });
}

async function checkConnection() {
  const label = document.querySelector("#connection-label");
  const dot = document.querySelector(".status-dot");
  try {
    const response = await fetch("/api/health");
    if (!response.ok) throw new Error("Backend health check failed");
    const health = await response.json();
    const provider = health.adzuna_configured ? "Adzuna" : "Arbeitnow";
    label.textContent = health.graph_available
      ? `Live data · ${provider}`
      : `${provider} live · graph unavailable`;
    dot.classList.add("ready");
  } catch {
    label.textContent = "Backend unavailable";
    dot.classList.add("error");
  }
}

function showNotice(message, success = false) {
  notice.textContent = message;
  notice.classList.toggle("success", success);
  notice.classList.remove("hidden");
}

function hideNotice() {
  notice.textContent = "";
  notice.classList.add("hidden");
  notice.classList.remove("success");
}

function setLoading(loading, label = "Building your brief…") {
  submitButton.disabled = loading;
  submitButton.querySelector("span:first-child").textContent = loading ? label : "Build my market brief";
}

async function requestResearch(url, payload) {
  const response = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = typeof data.detail === "string" ? data.detail : "Research could not be completed.";
    throw new Error(detail);
  }
  return data;
}

function renderResearch(data) {
  if (!data || data.status !== "complete") {
    throw new Error("The research response did not include a completed market brief.");
  }
  currentBrief = data.brief;
  currentPostings = data.postings || [];
  currentMetrics = data.metrics || {};
  const brief = data.brief || {};
  const metrics = currentMetrics;
  const role = metrics.role || document.querySelector("#role").value.trim();
  const location = metrics.location || document.querySelector("#location").value.trim();
  const country = document.querySelector("#country").selectedOptions[0].textContent;
  const hasMedianSalary = metrics.median_salary !== null && metrics.median_salary !== undefined;

  document.querySelector("#brief-title").textContent = `${role} market snapshot`;
  document.querySelector("#brief-subtitle").textContent = `${location || "Location to be confirmed"} · ${country} · ${metrics.source || "Live job data"}`;
  document.querySelector("#metric-postings").textContent = Number(metrics.posting_count || 0).toLocaleString();
  document.querySelector("#metric-companies").textContent = Number(metrics.company_count || 0).toLocaleString();
  document.querySelector(".metric-icon.peach").textContent =
    new Intl.NumberFormat(undefined, {
      style: "currency",
      currency: metrics.currency || "USD",
      maximumFractionDigits: 0,
    })
      .formatToParts(0)
      .find((part) => part.type === "currency")?.value || "$";
  document.querySelector("#metric-salary").textContent = hasMedianSalary ? new Intl.NumberFormat(undefined, { style: "currency", currency: metrics.currency || "USD", maximumFractionDigits: 0 }).format(metrics.median_salary) : "Not listed";
  document.querySelector("#salary-caption").textContent = hasMedianSalary ? `median of ${metrics.salary_count} disclosed ranges` : "not disclosed in available postings";
  document.querySelector("#metric-outlook").textContent = brief.hiring_outlook;
  document.querySelector("#outlook-reason").textContent =
    brief.hiring_outlook_reason || "Based on the available job listings.";
  document.querySelector("#executive-summary").textContent = brief.executive_summary;
  const sourceNote = document.querySelector("#source-note");
  sourceNote.replaceChildren();
  sourceNote.append(
    document.createTextNode(
      `${metrics.posting_count || 0} postings analyzed · ${metrics.salary_count || 0} with salary data · Source: `,
    ),
  );
  const sourceLink = document.createElement("a");
  sourceLink.href = metrics.source_url || "https://www.adzuna.com/";
  sourceLink.target = "_blank";
  sourceLink.rel = "noopener noreferrer";
  sourceLink.textContent = metrics.source || "job listings";
  sourceNote.append(sourceLink);
  const coverageNote = document.querySelector("#coverage-note");
  coverageNote.textContent =
    metrics.coverage_note ||
    "Market insights reflect source listings available at the time of research. Salary figures use disclosed pay only.";

  const insights = document.querySelector("#insights-list");
  insights.replaceChildren();
  brief.insights.forEach((insight, index) => {
    const item = document.createElement("article");
    item.className = "insight-item";
    const bullet = document.createElement("span");
    bullet.className = "insight-bullet";
    bullet.textContent = ["↗", "◉", "✦", "⌖"][index % 4];
    const copy = document.createElement("div");
    const title = document.createElement("h4");
    title.textContent = insight.title;
    const description = document.createElement("p");
    description.textContent = insight.description;
    copy.append(title, description);
    const confidence = document.createElement("span");
    confidence.className = "confidence";
    confidence.textContent = insight.confidence;
    item.append(bullet, copy, confidence);
    insights.append(item);
  });
  document.querySelector("#insight-count").textContent = `${brief.insights.length} signals`;

  const recommendations = document.querySelector("#recommendations-list");
  recommendations.replaceChildren();
  brief.recommendations.forEach((recommendation, index) => {
    const item = document.createElement("div");
    item.className = "recommendation-item";
    const number = document.createElement("span");
    number.textContent = String(index + 1).padStart(2, "0");
    const text = document.createElement("div");
    text.textContent = recommendation;
    item.append(number, text);
    recommendations.append(item);
  });

  const runNotes = document.querySelector("#run-notes-list");
  runNotes.replaceChildren();
  (brief.run_notes || []).forEach((note) => {
    const item = document.createElement("li");
    item.textContent = note;
    runNotes.append(item);
  });

  const rolesList = document.querySelector("#roles-list");
  rolesList.replaceChildren();
  document.querySelector("#roles-count").textContent = `${currentPostings.length} listings`;
  if (currentPostings.length === 0) {
    const empty = document.createElement("p");
    empty.className = "roles-empty";
    empty.textContent = metrics.source === "Illustrative sample data"
      ? "The sample preview doesn't include real job listings."
      : "No matching listings were returned for this search.";
    rolesList.append(empty);
  } else {
    currentPostings.slice(0, 8).forEach((posting) => {
      const item = document.createElement("article");
      item.className = "role-row";
      const details = document.createElement("div");
      const title = document.createElement("a");
      title.className = "role-title";
      title.textContent = typeof posting.title === "string" ? posting.title : "Untitled role";
      const url = typeof posting.redirect_url === "string" ? posting.redirect_url : "";
      try {
        const parsedUrl = new URL(url);
        if (parsedUrl.protocol === "https:" || parsedUrl.protocol === "http:") {
          title.href = parsedUrl.href;
          title.target = "_blank";
          title.rel = "noopener noreferrer";
        }
      } catch {
        title.removeAttribute("href");
      }
      const company = posting.company && typeof posting.company.display_name === "string"
        ? posting.company.display_name
        : "Employer not listed";
      const locationText = posting.location && typeof posting.location.display_name === "string"
        ? posting.location.display_name
        : "Location not listed";
      const meta = document.createElement("p");
      meta.textContent = `${company} · ${locationText} · via ${posting.source || metrics.source || "job source"}`;
      details.append(title, meta);
      const pay = document.createElement("span");
      pay.className = "role-pay";
      const min = posting.salary_min == null ? Number.NaN : Number(posting.salary_min);
      const max = posting.salary_max == null ? Number.NaN : Number(posting.salary_max);
      const period = String(posting.salary_period || "").toLowerCase();
      const currency = String(posting.salary_currency || metrics.salary_currency || metrics.currency || "USD").toUpperCase();
      if (Number.isFinite(min) && Number.isFinite(max) && annualSalaryPeriods.has(period) && currency === metrics.salary_currency) {
        const formatSalary = (value) => new Intl.NumberFormat(undefined, {
          style: "currency",
          currency,
          maximumFractionDigits: 0,
        }).format(value);
        pay.textContent = `${formatSalary(min)}–${formatSalary(max)} / year`;
      } else {
        pay.textContent = "Salary period not confirmed";
      }
      item.append(details, pay);
      rolesList.append(item);
    });
  }
  dashboard.classList.remove("hidden");
  dashboard.scrollIntoView({ behavior: "smooth", block: "start" });
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  hideNotice();
  clarificationCard.classList.add("hidden");
  searchPlanCard.classList.add("hidden");
  setLoading(true);
  try {
    const data = await requestResearch("/api/research", {
      role: document.querySelector("#role").value.trim(),
      location: document.querySelector("#location").value.trim() || null,
      country: document.querySelector("#country").value,
      seniority: document.querySelector("#seniority").value,
      workplace: document.querySelector("#workplace").value,
      currency: document.querySelector("#currency").value,
      preference_id: preferenceId,
    });
    if (data.status === "needs_clarification") {
      pendingSessionId = data.session_id;
      pendingClarificationField = data.field || "location";
      document.querySelector("#clarification-question").textContent = data.question;
      const input = document.querySelector("#clarification-location");
      const isRoleQuestion = pendingClarificationField === "role";
      input.placeholder = isRoleQuestion ? "e.g. Software Engineer" : "City, region, or remote";
      document.querySelector("#clarification-label").textContent = isRoleQuestion ? "Role specialization" : "Location";
      input.value = "";
      clarificationCard.classList.remove("hidden");
      input.focus();
      clarificationCard.scrollIntoView({ behavior: "smooth", block: "center" });
    } else if (data.status === "needs_search_plan_approval") {
      pendingSessionId = data.session_id;
      showSearchPlan(data);
    } else {
      renderResearch(data);
    }
  } catch (error) {
    showNotice(error.message);
  } finally {
    setLoading(false);
  }
});

clarificationForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  hideNotice();
  const continueButton = clarificationForm.querySelector("button");
  continueButton.disabled = true;
  continueButton.firstChild.textContent = "Researching… ";
  try {
    const answer = document.querySelector("#clarification-location").value.trim();
    document.querySelector(pendingClarificationField === "role" ? "#role" : "#location").value = answer;
    const data = await requestResearch("/api/research/resume", {
      session_id: pendingSessionId,
      answer,
    });
    if (data.status === "needs_clarification") {
      pendingSessionId = data.session_id;
      pendingClarificationField = data.field || "location";
      document.querySelector("#clarification-question").textContent = data.question;
      const isRoleQuestion = pendingClarificationField === "role";
      document.querySelector("#clarification-location").placeholder = isRoleQuestion
        ? "e.g. Software Engineer"
        : "City, region, or remote";
      document.querySelector("#clarification-label").textContent = isRoleQuestion
        ? "Role specialization"
        : "Location";
      document.querySelector("#clarification-location").value = "";
    } else if (data.status === "needs_search_plan_approval") {
      pendingSessionId = data.session_id;
      clarificationCard.classList.add("hidden");
      showSearchPlan(data);
    } else {
      pendingSessionId = null;
      clarificationCard.classList.add("hidden");
      renderResearch(data);
    }
  } catch (error) {
    showNotice(error.message);
  } finally {
    continueButton.disabled = false;
    continueButton.firstChild.textContent = "Continue ";
  }
});

document.querySelector("#approve-plan-button").addEventListener("click", async () => {
  hideNotice();
  const approveButton = document.querySelector("#approve-plan-button");
  approveButton.disabled = true;
  approveButton.firstChild.textContent = "Searching jobs… ";
  try {
    if (!pendingSessionId) {
      throw new Error("The search session expired. Start a new research request.");
    }
    const data = await requestResearch("/api/research/resume", {
      session_id: pendingSessionId,
      answer: "approve",
      search_plan: {
        role: document.querySelector("#plan-role").value.trim(),
        location: document.querySelector("#plan-location").value.trim(),
        country: document.querySelector("#country").value,
        seniority: document.querySelector("#seniority").value,
        workplace: document.querySelector("#workplace").value,
        currency: document.querySelector("#currency").value,
        title_variants: document.querySelector("#plan-title-variants").value
          .split(",")
          .map((variant) => variant.trim())
          .filter(Boolean),
        posted_within_days: document.querySelector("#plan-date-window").value
          ? Number(document.querySelector("#plan-date-window").value)
          : null,
        target_count: Number(document.querySelector("#plan-target-count").value),
        results_per_page: 50,
      },
    });
    if (data.status === "needs_search_plan_approval") {
      pendingSessionId = data.session_id;
      return;
    }
    if (data.status === "needs_clarification") {
      pendingSessionId = data.session_id;
      pendingClarificationField = data.field || "location";
      document.querySelector("#clarification-question").textContent = data.question;
      searchPlanCard.classList.add("hidden");
      clarificationCard.classList.remove("hidden");
      document.querySelector("#clarification-location").value = "";
      document.querySelector("#clarification-location").focus();
      return;
    }
    searchPlanCard.classList.add("hidden");
    pendingSessionId = null;
    renderResearch(data);
  } catch (error) {
    showNotice(error.message);
  } finally {
    approveButton.disabled = false;
    approveButton.firstChild.textContent = "Approve & search ";
  }
});

function makeDemoData() {
  const role = document.querySelector("#role").value.trim() || "Product Designer";
  const location = document.querySelector("#location").value.trim() || "New York, NY";
  const country = document.querySelector("#country").selectedOptions[0].textContent;
  const currencyByCountry = {
    us: "USD",
    gb: "GBP",
    ca: "CAD",
    au: "AUD",
    de: "EUR",
    fr: "EUR",
    in: "INR",
  };
  return {
    brief: {
      executive_summary: `This is an illustrative preview for ${role} roles in ${location}. Sample numbers below are placeholders to show how a completed market brief is presented; they are not live market data.`,
      insights: [
        { title: "Demand is concentrated", description: "A completed report groups active openings by employer and highlights where hiring activity is most visible.", confidence: "Low", evidence_count: 0 },
        { title: "Compare salary disclosures", description: "When listings include salary ranges, the brief summarizes disclosed values separately from postings without pay information.", confidence: "Low", evidence_count: 0 },
        { title: "Look beyond job titles", description: "Skills and role wording in live listings can help uncover adjacent talent pools for your search.", confidence: "Low", evidence_count: 0 },
      ],
      recommendations: [
        "Compare role requirements across several employers before finalizing your scorecard.",
        "Use disclosed salary ranges as directional context, not as a substitute for your compensation bands.",
        "Revisit the market brief as new listings appear and hiring priorities change.",
      ],
      hiring_outlook: "Competitive",
      hiring_outlook_reason: "Illustrative preview only; this is not a live market assessment.",
      run_notes: ["This is an illustrative preview, not live job-market data."],
    },
    metrics: { posting_count: 128, company_count: 46, median_salary: 142000, salary_count: 31, salary_currency: currencyByCountry[document.querySelector("#country").value] || "USD", currency: currencyByCountry[document.querySelector("#country").value] || "USD", salary_disclosure_share: 0.24, salary_middle_50: { lower: 110000, upper: 175000 }, top_employers: [], top_skills: [], source: "Illustrative sample data" },
    postings: [],
  };
}

document.querySelector("#demo-button").addEventListener("click", () => {
  hideNotice();
  if (!document.querySelector("#role").value.trim()) {
    document.querySelector("#role").value = "Product Designer";
  }
  if (!document.querySelector("#location").value.trim()) {
    document.querySelector("#location").value = "New York, NY";
  }
  renderResearch(makeDemoData());
  showNotice("You’re viewing an illustrative sample, not live job-market data.", true);
});

document.querySelector("#country").addEventListener("change", (event) => {
  document.querySelector("#currency").value = currencyByCountry[event.target.value] || "USD";
});

function downloadFile(filename, content, mimeType) {
  const link = document.createElement("a");
  const url = URL.createObjectURL(new Blob([content], { type: mimeType }));
  link.href = url;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

document.querySelector("#download-json").addEventListener("click", () => {
  if (!currentBrief) return;
  downloadFile("market-brief.json", JSON.stringify({ brief: currentBrief, metrics: currentMetrics, postings: currentPostings }, null, 2), "application/json");
});

document.querySelector("#download-md").addEventListener("click", () => {
  if (!currentBrief) return;
  const lines = [
    `# ${document.querySelector("#brief-title").textContent}`,
    "",
    document.querySelector("#brief-subtitle").textContent,
    "",
    "## Executive summary",
    "",
    currentBrief.executive_summary,
    "",
    `## Hiring outlook\n\n**${currentBrief.hiring_outlook}.** ${currentBrief.hiring_outlook_reason || ""}`,
    "",
    "## Market metrics",
    "",
    `- Unique postings: ${currentMetrics.posting_count}`,
    `- Top employers: ${(currentMetrics.top_employers || []).map(([name, count]) => `${name} (${count})`).join(", ") || "Not available"}`,
    `- Salary disclosure: ${Math.round((currentMetrics.salary_disclosure_share || 0) * 100)}%`,
    `- Median annual salary: ${currentMetrics.median_salary == null ? "Not available" : `${currentMetrics.salary_currency} ${Math.round(currentMetrics.median_salary).toLocaleString()}`}`,
    `- Middle 50% annual salary: ${currentMetrics.salary_middle_50?.lower == null ? "Not available" : `${currentMetrics.salary_currency} ${Math.round(currentMetrics.salary_middle_50.lower).toLocaleString()}–${Math.round(currentMetrics.salary_middle_50.upper).toLocaleString()}`}`,
    `- Top skills: ${(currentMetrics.top_skills || []).map(([name, count]) => `${name} (${count})`).join(", ") || "Not detected"}`,
    "",
    "## Market insights",
    "",
    ...currentBrief.insights.flatMap((insight) => [`### ${insight.title}`, "", insight.description, `Confidence: ${insight.confidence}`, ""]),
    "## Recommendations",
    "",
    ...currentBrief.recommendations.map((recommendation) => `- ${recommendation}`),
    "",
    "## Run notes",
    "",
    ...(currentBrief.run_notes || []).map((note) => `- ${note}`),
    "",
  ];
  downloadFile("market-brief.md", lines.join("\n"), "text/markdown");
});

checkConnection();
loadCurrencyPreference();
