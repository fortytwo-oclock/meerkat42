(() => {
  // Mobile navigation drawer
  const navToggle = document.getElementById("nav-toggle");
  const siteNav = document.getElementById("site-nav");
  if (navToggle && siteNav) {
    navToggle.addEventListener("click", () => {
      const expanded = navToggle.getAttribute("aria-expanded") === "true";
      navToggle.setAttribute("aria-expanded", String(!expanded));
      siteNav.classList.toggle("open", !expanded);
    });
    siteNav.querySelectorAll("a").forEach((link) => {
      link.addEventListener("click", () => {
        navToggle.setAttribute("aria-expanded", "false");
        siteNav.classList.remove("open");
      });
    });
  }

  // Deploy quickstart tabs & copy button
  const tabButtons = Array.from(document.querySelectorAll("[data-tab-target]"));
  const tabPanels = Array.from(document.querySelectorAll("[data-tab-panel]"));
  const copyBtn = document.getElementById("copy-snippet-btn");

  const getActiveCode = () => {
    const activePanel = tabPanels.find((panel) => !panel.hidden);
    if (!activePanel) return "";
    const code = activePanel.querySelector("code");
    return code ? code.innerText.trim() : "";
  };

  tabButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.getAttribute("data-tab-target");
      tabButtons.forEach((b) => {
        b.setAttribute("aria-selected", String(b === btn));
      });
      tabPanels.forEach((panel) => {
        panel.hidden = panel.getAttribute("data-tab-panel") !== target;
      });
      if (copyBtn) copyBtn.textContent = "Copy";
    });
  });

  if (copyBtn) {
    copyBtn.addEventListener("click", async () => {
      const text = getActiveCode();
      if (!text) return;
      try {
        await navigator.clipboard.writeText(text);
        copyBtn.textContent = "Copied";
        window.setTimeout(() => {
          copyBtn.textContent = "Copy";
        }, 1800);
      } catch {
        copyBtn.textContent = "Select & Copy";
      }
    });
  }

  // Subtle simulated fleet heartbeat preview (pauseable)
  const toggleBtn = document.getElementById("telemetry-toggle");
  const rows = Array.from(document.querySelectorAll("[data-node-row]"));
  const prefersReduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  let running = !prefersReduced;

  const baseMetrics = [
    { cpu: 14.2, mem: 38 },
    { cpu: 22.8, mem: 61 },
    { cpu: 8.4, mem: 44 },
    { cpu: 5.1, mem: 52 },
  ];

  const tick = () => {
    if (!running) return;
    rows.forEach((row, i) => {
      const base = baseMetrics[i];
      if (!base) return;
      const cpuEl = row.querySelector("[data-cpu]");
      const memEl = row.querySelector("[data-mem]");
      const cpuVal = Math.max(1.2, base.cpu + (Math.random() - 0.5) * 3.4);
      const memVal = Math.min(96, Math.max(18, Math.round(base.mem + (Math.random() - 0.5) * 2)));
      if (cpuEl) cpuEl.textContent = `${cpuVal.toFixed(1)}% CPU`;
      if (memEl) memEl.textContent = `${memVal}% MEM`;
    });
  };

  if (toggleBtn) {
    toggleBtn.textContent = running ? "Pause" : "Resume";
    toggleBtn.addEventListener("click", () => {
      running = !running;
      toggleBtn.textContent = running ? "Pause" : "Resume";
      if (running) tick();
    });
  }

  window.setInterval(tick, 2800);

  // Managed Cloud Hub Early Access Waitlist
  const waitlistForm = document.getElementById("waitlist-form");
  const waitlistEmail = document.getElementById("waitlist-email");
  const waitlistDevices = document.getElementById("waitlist-devices");
  const waitlistSubmit = document.getElementById("waitlist-submit");
  const waitlistStatus = document.getElementById("waitlist-status");

  if (waitlistForm && waitlistEmail && waitlistSubmit && waitlistStatus) {
    waitlistForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      const email = waitlistEmail.value.trim();
      const devices = waitlistDevices ? waitlistDevices.value : "";
      const hpInput = waitlistForm.querySelector('input[name="website"]');
      const website = hpInput ? hpInput.value : "";

      if (!email || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
        waitlistStatus.dataset.state = "error";
        waitlistStatus.textContent = "Please enter a valid email address.";
        waitlistEmail.focus();
        return;
      }

      waitlistSubmit.disabled = true;
      waitlistSubmit.textContent = "Joining...";
      waitlistStatus.dataset.state = "";
      waitlistStatus.textContent = "";

      try {
        const res = await fetch("https://api.openmeerkat.com/api/waitlist", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            email,
            plan: "dedicated-box-199",
            devices_estimate: devices,
            source: window.location.hostname || "openmeerkat.com",
            website,
          }),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok || !data.ok) {
          throw new Error(data.error || "Could not submit request right now.");
        }
        waitlistStatus.dataset.state = "ok";
        waitlistStatus.textContent = data.already_joined
          ? "We already have your Dedicated Box request on file—we'll follow up shortly."
          : "Request received! We'll email you to provision your dedicated OpenMeerkat server.";
        waitlistEmail.value = "";
      } catch (err) {
        waitlistStatus.dataset.state = "error";
        waitlistStatus.textContent = err instanceof Error ? err.message : "Something went wrong. Please try again.";
      } finally {
        waitlistSubmit.disabled = false;
        waitlistSubmit.textContent = "Request Dedicated Box";
      }
    });
  }

  // Monthly / Yearly pricing toggle
  const billingBtns = Array.from(document.querySelectorAll("[data-billing-interval]"));
  if (billingBtns.length > 0) {
    billingBtns.forEach((btn) => {
      btn.addEventListener("click", () => {
        const chosen = btn.getAttribute("data-billing-interval") === "year" ? "year" : "month";
        billingBtns.forEach((b) => {
          const active = b === btn;
          b.classList.toggle("active", active);
          b.setAttribute("aria-pressed", String(active));
        });
        document.querySelectorAll("[data-price-month]").forEach((el) => {
          el.textContent = chosen === "year" ? el.getAttribute("data-price-year") : el.getAttribute("data-price-month");
        });
        document.querySelectorAll("[data-unit-month]").forEach((el) => {
          el.textContent = chosen === "year" ? el.getAttribute("data-unit-year") : el.getAttribute("data-unit-month");
        });
      });
    });
  }

  // Copy MCP JSON snippet
  const copyMcpBtn = document.getElementById("copy-mcp-btn");
  const mcpConfigCode = document.getElementById("mcp-config-code");
  if (copyMcpBtn && mcpConfigCode) {
    copyMcpBtn.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(mcpConfigCode.innerText.trim());
        copyMcpBtn.textContent = "Copied";
        window.setTimeout(() => {
          copyMcpBtn.textContent = "Copy JSON";
        }, 1800);
      } catch {
        copyMcpBtn.textContent = "Select & Copy";
      }
    });
  }
})();
