(() => {
  const form = document.getElementById("international-v2-form");
  if (!form) return;

  const params = new URLSearchParams(window.location.search);
  const adSource = params.get("source") || params.get("utm_source") || "direct";
  const source = `international-v2:${adSource}`;
  const querySnapshotId = params.get("snapshot_id");

  let savedLead = {};
  try {
    savedLead = JSON.parse(localStorage.getItem("nourisherLead") || "{}");
  } catch (_) {
    savedLead = {};
  }

  const field = (name) => form.querySelector(`[name="${name}"]`);
  if (savedLead.name && field("name")) field("name").value = savedLead.name;
  if (savedLead.email && field("email")) field("email").value = savedLead.email;
  if (savedLead.phone && field("phone")) field("phone").value = savedLead.phone;

  const prefillFields = [
    "name", "email", "country", "phone", "age_range", "goal_primary", "goal_secondary",
    "frustration", "readiness", "timeline", "why_now"
  ];

  prefillFields.forEach((name) => {
    const value = params.get(name);
    if (!value) return;
    const fields = [...form.querySelectorAll(`[name="${name}"]`)];
    if (!fields.length) return;

    if (fields[0].type === "radio" || fields[0].type === "checkbox") {
      const values = value.split(",").map((item) => item.trim());
      fields.forEach((item) => {
        item.checked = values.includes(item.value);
      });
    } else {
      fields[0].value = value;
    }
  });

  const goalPrimary = document.getElementById("v2-goal-primary");
  const goalSecondary = document.getElementById("v2-goal-secondary");

  goalPrimary?.addEventListener("change", () => {
    [...goalSecondary.options].forEach((option) => {
      option.disabled = option.value && option.value === goalPrimary.value;
    });
    if (goalSecondary.value === goalPrimary.value) {
      goalSecondary.value = "";
    }
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!form.checkValidity()) {
      form.reportValidity();
      return;
    }

    const goals = [goalPrimary?.value, goalSecondary?.value].filter(Boolean);
    const submit = form.querySelector('button[type="submit"]');
    submit.disabled = true;
    submit.textContent = "Sending…";

    const payload = {
      name: field("name")?.value.trim() || "",
      email: field("email")?.value.trim() || "",
      phone: field("phone")?.value.trim() || "",
      country: field("country")?.value || "",
      age_range: field("age_range")?.value || "",
      occupation: "International enquiry",
      goals,
      frustration: field("frustration")?.value || "",
      readiness: field("readiness")?.value || "",
      timeline: field("timeline")?.value || "",
      why_now: field("why_now")?.value.trim() || "",
      source,
      snapshot_id: querySnapshotId ? Number(querySnapshotId) : null,
      website: ""
    };

    try {
      const response = await fetch("/transformation-interest", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });

      const responseText = await response.text();
      let data = {};
      try {
        data = responseText ? JSON.parse(responseText) : {};
      } catch (_) {
        console.error("International enquiry returned non JSON response:", response.status, responseText);
        throw new Error(
          response.status >= 500
            ? "Something went wrong while saving your enquiry. Please try again in a moment."
            : "We couldn't send your enquiry. Please check your details and try again."
        );
      }

      if (!response.ok || data.status !== "saved") {
        throw new Error(data.message || data.detail || "We couldn't send your enquiry. Please try again.");
      }

      // Use a relative redirect rather than constructing a URL from window.location.origin.
      // This is more reliable in Safari and Render preview environments.
      const thankYouPath =
        "/transformation-interest-international-thank-you" +
        "?interest_id=" + encodeURIComponent(String(data.interest_id)) +
        "&name=" + encodeURIComponent(payload.name);
      window.location.assign(thankYouPath);
    } catch (error) {
      console.error("International v2 enquiry submission failed:", error);
      alert(error.message || "We couldn't send your enquiry. Please try again.");
      submit.disabled = false;
      submit.textContent = "I'd like to explore NourisHer →";
    }
  });
})();