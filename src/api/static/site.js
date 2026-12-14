// Shared header, footer, and sign-in handling for every page.
(() => {
  const GITHUB_URL = "https://github.com/sasi-kalyan/agent-penguin";
  const AUTHOR = "sasi-kalyan";
  const NAV = [
    { label: "Tunnelizer", href: "/connector", title: "Connect to a server and investigate" },
    { label: "GitHub", href: GITHUB_URL, external: true, title: "Source code" },
    { label: "Blog", href: "/blog", title: "Releases, features and architecture" },
  ];

  // Any API call that comes back 401 means the sign-in expired.
  const nativeFetch = window.fetch.bind(window);
  window.fetch = async (...args) => {
    const res = await nativeFetch(...args);
    if (res.status === 401 && location.pathname !== "/login") location.assign("/login");
    return res;
  };

  function el(tag, props = {}, ...children) {
    const node = Object.assign(document.createElement(tag), props);
    node.append(...children);
    return node;
  }

  function buildHeader() {
    const nav = el("nav", { className: "site-nav", ariaLabel: "Main" });
    for (const item of NAV) {
      const link = el("a", { href: item.href, title: item.title }, item.label);
      if (item.external) { link.target = "_blank"; link.rel = "noopener noreferrer"; }
      else if (location.pathname === item.href) link.setAttribute("aria-current", "page");
      nav.append(link);
    }
    const user = el("div", { className: "site-user", id: "site-user" });
    const brand = el("a", { className: "brand", href: "/" },
      el("img", { src: "/static/logo.svg", alt: "", width: 32, height: 37 }), "Agent Penguin");
    return el("header", { className: "site-header" }, brand, nav, user);
  }

  function buildFooter() {
    const author = el("a", { href: GITHUB_URL, target: "_blank", rel: "noopener noreferrer" }, AUTHOR);
    const version = el("span", { id: "site-version" }, "Agent Version 1.0");
    return el("footer", { className: "site-footer" }, "Idea and agent created by ", author, " | ", version);
  }

  async function showUser() {
    const box = document.getElementById("site-user");
    if (location.pathname === "/login") return;
    const res = await nativeFetch("/auth/me");
    if (!res.ok) {
      box.append(el("a", { href: "/login" }, "Sign in"));
      return;
    }
    const { username } = await res.json();
    const out = el("button", { type: "button" }, "Sign out");
    out.addEventListener("click", async () => {
      await nativeFetch("/auth/logout", { method: "POST" });
      location.assign("/login");
    });
    box.append(`Signed in as ${username}`, out);
  }

  async function showVersion() {
    try {
      const res = await nativeFetch("/health");
      if (res.ok) document.getElementById("site-version").textContent = `Agent Version v${(await res.json()).version}`;
    } catch (err) {
      // The built-in version text stays.
    }
  }

  function buildBanner() {
    return el("div", { className: "beta-banner", role: "note" },
      el("strong", {}, "Beta - for testing only. "),
      "Tested on OverTheWire Bandit servers, not on real production systems. Development in progress; do not point it at production servers.");
  }

  document.head.append(el("link", { rel: "icon", type: "image/svg+xml", href: "/static/logo.svg" }));
  document.body.prepend(buildBanner());
  document.body.prepend(buildHeader());
  document.body.append(buildFooter());
  showUser();
  showVersion();
})();
