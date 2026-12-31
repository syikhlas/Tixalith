import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  ChartColumn,
  Layers,
  MessageSquareText,
  BookOpen,
  ClipboardCheck,
  UserPlus,
  History,
  LogOut,
  ArrowRight,
  ArrowUp,
  RotateCw,
  FileText,
  ShieldCheck,
  Ticket,
  Plus,
  CheckCircle2,
  Menu,
  X,
} from "lucide-react";

const categories = {
  it: "Internal IT",
  support: "Technical support",
  onboarding: "Onboarding",
  policy: "Company policy",
  security: "Security",
  legal: "Legal",
  compliance: "Compliance",
};
const names = {
  Ask: MessageSquareText,
  Knowledge: BookOpen,
  Reviews: ClipboardCheck,
  Insights: ChartColumn,
  Tickets: Ticket,
  Invites: UserPlus,
  Audit: History,
};
const choices = Object.entries(categories).map(([k, v]) => (
  <option key={k} value={k}>
    {v}
  </option>
));
const Brand = () => (
  <div className="brand">
    <Layers size={31} /> Tixalith
  </div>
);
const read = (e) => Object.fromEntries(new FormData(e.currentTarget));
const nice = (s) => s?.replaceAll("_", " ");
function Field({ label, ...props }) {
  return (
    <label>
      {label}
      <input required {...props} />
    </label>
  );
}
function Status({ value }) {
  return <span className={"pill " + value}>{nice(value)}</span>;
}
function Citation({ c }) {
  return (
    <blockquote>
      <b>
        <FileText size={15} />
        {c.title} · v{c.version} · ¶{c.paragraph}
      </b>
      {c.quote}
    </blockquote>
  );
}
function Busy({ busy }) {
  return busy ? <small role="status">Working…</small> : null;
}

async function call(path, token, body, method) {
  const headers = token ? { Authorization: "Bearer " + token } : {};
  if (body && !(body instanceof FormData)) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(body);
  }
  const res = await fetch(path, {
    headers,
    body,
    method: method || (body ? "POST" : "GET"),
    cache: "no-store",
  });
  if (res.status === 204) return null;
  const data = await res.json();
  if (!res.ok) {
    const msg = Array.isArray(data.detail)
      ? data.detail.map((x) => x.loc.at(-1) + " · " + x.msg).join(" / ")
      : data.detail;
    throw Object.assign(new Error(msg || "Request failed"), {
      status: res.status,
    });
  }
  return data;
}
function Login({ done }) {
  const [mode, set] = useState("Sign in"),
    [err, error] = useState(""),
    [busy, wait] = useState(false);
  async function submit(e) {
    e.preventDefault();
    const { email, password, ...other } = read(e);
    wait(true);
    error("");
    try {
      if (mode !== "Sign in")
        await call("/auth/register", null, { email, password, ...other });
      const { access_token: t } = await call("/auth/login", null, {
        email,
        password,
      });
      done({ token: t, user: await call("/auth/me", t) });
    } catch (x) {
      error(x.message);
    } finally {
      wait(false);
    }
  }
  return (
    <main className="login">
      <section className="intro">
        <Brand />
        <div>
          <span className="kicker">Knowledge workspace</span>
          <h1>
            Company answers,
            <br />
            with <em>sources.</em>
          </h1>
          <p>
            Find an approved guide, ask for a review and follow the decision
            back to the document.
          </p>
        </div>
        <svg className="art" viewBox="0 0 600 270" aria-hidden="true">
          {Array.from({ length: 15 }, (_, i) => (
            <path
              key={i}
              d={
                "M-20 " +
                (95 + i * 11) +
                " Q140 " +
                (320 - i * 6) +
                " 295 " +
                (140 + i * 8) +
                " T630 " +
                (75 + i * 12)
              }
              fill="none"
              stroke={i === 5 ? "#baffce" : "#409688"}
              strokeWidth={i === 5 ? 3 : 1}
            />
          ))}
          <circle cx="295" cy="180" r="8" fill="#baffce" />
        </svg>
        <small>
          <ShieldCheck size={17} /> Self-hosted workspace
        </small>
      </section>
      <section className="access">
        <form onSubmit={submit}>
          <h2>{mode === "Sign in" ? "Welcome back" : mode}</h2>
          <p>
            {mode === "Sign in"
              ? "Sign in to your Tixalith workspace."
              : mode === "Join a team"
                ? "Use the invitation from your administrator."
                : "Create a separate organization as its administrator."}
          </p>
          {mode !== "Sign in" &&
            (mode === "Join a team" ? (
              <Field label="Invitation code" name="invite" type="password" />
            ) : (
              <Field label="Organization" name="organization" />
            ))}
          <Field
            label="Work email"
            type="email"
            name="email"
            autoComplete="username"
            placeholder="you@company.com"
          />
          <Field
            label="Password"
            type="password"
            name="password"
            minLength={15}
            maxLength={256}
            autoComplete={
              mode === "Sign in" ? "current-password" : "new-password"
            }
            placeholder="At least 15 characters"
          />
          {err && <p role="alert">{err}</p>}
          <button disabled={busy}>
            {busy ? "Please wait…" : mode}
            <ArrowRight size={17} />
          </button>
          <div className="row">
            {["Sign in", "Create workspace", "Join a team"]
              .filter((m) => m !== mode)
              .map((m) => (
                <button
                  key={m}
                  type="button"
                  className="link"
                  onClick={() => {
                    error("");
                    set(m);
                  }}
                >
                  {m}
                </button>
              ))}
          </div>
        </form>
      </section>
    </main>
  );
}

function Ask({ items, send, busy }) {
  const [q, question] = useState(""),
    [category, select] = useState("it");
  return (
    <>
      <h1>What do you need help with?</h1>
      <p>Search approved guides or send a question for review.</p>
      <form
        className="composer"
        onSubmit={async (e) => {
          e.preventDefault();
          if (await send("/ask", { question: q, category })) question("");
        }}
      >
        <textarea
          aria-label="Question"
          required
          minLength={3}
          maxLength={1000}
          value={q}
          onChange={(e) => question(e.target.value)}
          placeholder="How do I request VPN access?"
        />
        <div className="row">
          <select
            aria-label="Category"
            value={category}
            onChange={(e) => select(e.target.value)}
          >
            {choices}
          </select>
          <button disabled={busy}>
            Ask <ArrowUp size={16} />
          </button>
        </div>
      </form>
      <div className="tags">
        {[
          "How do I request VPN access?",
          "Where do I collect my laptop?",
          "How long are VPN logs retained?",
        ].map((v, i) => (
          <button
            className="sub"
            key={v}
            onClick={() => {
              question(v);
              select(["it", "onboarding", "compliance"][i]);
            }}
          >
            {["VPN access", "New laptop", "Log retention"][i]}
          </button>
        ))}
      </div>
      <h3>Recent questions</h3>
      {!items.length && (
        <div className="empty">
          Your questions and review decisions will appear here.
        </div>
      )}
      {items.map((i) => (
        <article key={i.id}>
          <div className="row">
            <small>{categories[i.category]}</small>
            <Status value={i.status} />
          </div>
          <h3>{i.question}</h3>
          {i.answer ? (
            <p>{i.answer}</p>
          ) : (
            <p>
              {nice(i.reason)}
              {i.status === "stale" ? " · Ask again for current guidance." : ""}
            </p>
          )}
          {i.citations.map((c) => (
            <Citation key={c.version_id} c={c} />
          ))}
        </article>
      ))}
    </>
  );
}
function Library({ items, send, user }) {
  const [file, upload] = useState(false);
  async function submit(e) {
    e.preventDefault();
    const f = e.currentTarget,
      data = new FormData(f);
    const payload = file
      ? data
      : {
          ...Object.fromEntries(data),
          questions: data.get("questions").split("\n").filter(Boolean),
        };
    if (await send(file ? "/documents/upload" : "/documents", payload))
      f.reset();
  }
  return (
    <>
      {user.role !== "reviewer" && (
        <details>
          <summary>
            <Plus size={17} /> Add a document
          </summary>
          <form onSubmit={submit}>
            <div className="grid">
              <Field label="Title" name="title" />
              <Field
                label="Document slug"
                name="document"
                placeholder="network-guide"
                pattern="[a-z0-9\-]+"
              />
              <Field label="Topic" name="topic" placeholder="vpn-access" />
              <label>
                Category<select name="category">{choices}</select>
              </label>
            </div>
            <label>
              Input
              <select
                value={file ? "file" : "text"}
                onChange={(e) => upload(e.target.value === "file")}
              >
                <option value="text">Paste text</option>
                <option value="file">Upload PDF or DOCX</option>
              </select>
            </label>
            {file ? (
              <Field
                label="File · up to 5 MiB"
                name="file"
                type="file"
                accept=".pdf,.docx"
              />
            ) : (
              <label>
                Document text
                <textarea
                  name="body"
                  required
                  minLength={5}
                  maxLength={32000}
                />
              </label>
            )}
            <label>
              Optional FAQ questions, one per line
              <textarea
                name="questions"
                placeholder="The first paragraph must fully answer each question."
              />
            </label>
            <button>Submit draft</button>
          </form>
        </details>
      )}
      {items.map((i) => (
        <details key={i.id}>
          <summary>
            <FileText size={17} />
            {i.title} · v{i.version}
            <Status value={i.status} />
          </summary>
          <small>
            {i.document} · {i.topic} · {categories[i.category]}
          </small>
          <p>{i.body}</p>
          {i.questions.map((v, k) => (
            <p key={k}>FAQ · {v}</p>
          ))}
          {user.role === "reviewer" &&
            ["approved", "draft"].includes(i.status) && (
              <button
                onClick={() =>
                  send(
                    "/documents/" +
                      i.id +
                      "/" +
                      (i.status === "draft" ? "approve" : "withdraw"),
                    {},
                  )
                }
              >
                {i.status === "draft"
                  ? "Approve document"
                  : "Withdraw document"}
              </button>
            )}
        </details>
      ))}
    </>
  );
}
function Insights({ stats }) {
  const reasons = Object.entries(stats.reasons).sort((a, b) => b[1] - a[1]);
  return (
    <>
      <p>All cases in your organization, including historical decisions.</p>
      <div style={{display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(145px,1fr))", gap: 12}}>
        {Object.entries({pending: "Pending", approved: "Human approved", rejected: "Rejected", automatic: "Automatic"}).map(([key, label]) => (
          <article key={key}>
            <small>{label}</small>
            <strong style={{fontSize: 30, color: "var(--green)"}}>{stats[key]}</strong>
          </article>
        ))}
      </div>
      <article>
        <h3>Why cases need review</h3>
        {stats.oldest ? <p>Oldest open case since {new Date(stats.oldest * 1000).toLocaleString()}</p> : <p>The queue is clear.</p>}
        {reasons.map(([reason, count]) => (
          <div key={reason}>
            <div className="row"><span>{nice(reason)}</span><b>{count} of {stats.pending}</b></div>
            <progress aria-label={nice(reason)} style={{width: "100%", accentColor: "var(--green)"}} value={count} max={stats.pending} />
          </div>
        ))}
      </article>
    </>
  );
}

function Review({ item: i, send, user }) {
  const [source, set] = useState(i.citations[0]?.version_id || "");
  return (
    <article>
      <div className="row">
        <small>
          {categories[i.category]} · {nice(i.reason)}
        </small>
        <Status value={i.stale ? "stale" : "pending"} />
      </div>
      <h3>{i.question}</h3>
      {i.citations.map((c) => (
        <Citation key={c.version_id} c={c} />
      ))}
      {i.draft && <p>Model draft · {i.draft.text}</p>}
      {i.requester === user.id ? (
        <p>Another reviewer must decide this case.</p>
      ) : (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            const action = e.nativeEvent.submitter.value;
            const draft = source === "draft";
            send("/reviews/" + i.id, {
              action,
              rationale: read(e).rationale,
              ...(action === "approve"
                ? {
                    version_id: draft ? i.draft.version_id : source,
                    use_draft: draft,
                  }
                : {}),
            });
          }}
        >
          {i.citations.length > 0 && !i.stale && (
            <label>
              Answer to release
              <select value={source} onChange={(e) => set(e.target.value)}>
                {i.citations.map((c) => (
                  <option key={c.version_id} value={c.version_id}>
                    {c.title} · v{c.version} · ¶{c.paragraph}
                  </option>
                ))}
                {i.draft && <option value="draft">Reviewed model draft</option>}
              </select>
            </label>
          )}
          <Field
            name="rationale"
            label="Reason for decision"
            minLength={5}
            maxLength={500}
          />
          <div className="row">
            <button value="reject" className="sub">
              Reject
            </button>
            {source && !i.stale && (
              <button value="approve">Approve answer</button>
            )}
          </div>
        </form>
      )}
    </article>
  );
}
function Workspace({ session, exit }) {
  const { user, token } = session,
    role = user.role;
  const [page, go] = useState("Ask"),
    [rows, show] = useState([]),
    [busy, wait] = useState(false),
    [error, warn] = useState(""),
    [code, invite] = useState(""),
    [menu, toggle] = useState(false);
  const routes = {
    Ask: "/cases",
    Knowledge: "/documents",
    Reviews: "/reviews",
    Insights: "/reviews/metrics",
    Audit: "/audit",
    Tickets: "/tickets",
  };
  const pages = [
    "Ask",
    ...(role === "viewer" ? [] : ["Knowledge"]),
    ...(role === "reviewer" ? ["Reviews", "Insights"] : []),
    "Tickets",
    ...(role === "admin" ? ["Invites"] : []),
    ...(["admin", "reviewer"].includes(role) ? ["Audit"] : []),
  ];
  const writable = ["admin", "agent"].includes(role);
  async function send(path, body, method) {
    if (busy) return false;
    wait(true);
    warn("");
    try {
      if (path) {
        const result = await call(path, token, body, method);
        if (result?.invite) invite(result.invite);
      }
      if (routes[page]) show(await call(routes[page], token));
      return true;
    } catch (e) {
      if (e.status === 401) exit();
      else warn(e.message);
      return false;
    } finally {
      wait(false);
    }
  }
  useEffect(() => {
    send();
  }, [page]);
  return (
    <div className="shell">
      <aside className={menu ? "open" : ""}>
        <Brand />
        <small>Workspace</small>
        {pages.map((p) => {
          const Icon = names[p];
          return (
            <button
              key={p}
              disabled={busy}
              className={page === p ? "active" : ""}
              onClick={() => {
                toggle(false);
                if (page !== p) {
                  show([]);
                  invite("");
                  go(p);
                }
              }}
            >
              <Icon size={18} />
              {p}
            </button>
          );
        })}
        <footer>
          <b>{user.email}</b>
          <small>{role}</small>
          <button onClick={exit}>
            <LogOut size={16} /> Sign out
          </button>
        </footer>
      </aside>
      <main>
        <header>
          <button
            className="mobile sub"
            aria-label="Menu"
            onClick={() => toggle(!menu)}
          >
            {menu ? <X /> : <Menu />}
          </button>
          <b>{page}</b>
          <Busy busy={busy} />
          <button className="sub" onClick={() => send()} disabled={busy}>
            <RotateCw size={15} /> Refresh
          </button>
        </header>
        <section className="content" key={page}>
          {page !== "Ask" && <h1>{page}</h1>}
          {error && <p role="alert">{error}</p>}
          {page === "Ask" && <Ask items={rows} send={send} busy={busy} />}
          {page === "Knowledge" && (
            <Library items={rows} send={send} user={user} />
          )}
          {page === "Insights" && rows.reasons && <Insights stats={rows} />}
          {page === "Reviews" &&
            rows.map((i) => (
              <Review item={i} key={i.id} send={send} user={user} />
            ))}
          {page === "Invites" && (
            <article>
              <h3>Invite a teammate</h3>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  send("/organizations/invites", read(e));
                }}
              >
                <label>
                  Role
                  <select name="role">
                    <option>viewer</option>
                    <option>agent</option>
                    <option>reviewer</option>
                  </select>
                </label>
                <button>Create one-time code</button>
              </form>
              {code && (
                <>
                  <p>Share privately. Expires in one hour.</p>
                  <code>{code}</code>
                </>
              )}
            </article>
          )}
          {page === "Tickets" && (
            <>
              {writable && (
                <details>
                  <summary>
                    <Plus size={17} /> New ticket
                  </summary>
                  <form
                    onSubmit={async (e) => {
                      e.preventDefault();
                      const f = e.currentTarget;
                      if (await send("/tickets", read(e))) f.reset();
                    }}
                  >
                    <Field label="Subject" name="subject" />
                    <label>
                      Description
                      <textarea name="description" required />
                    </label>
                    <button>Create ticket</button>
                  </form>
                </details>
              )}
              {rows.map((i) => (
                <article key={i.id}>
                  <div className="row">
                    <b>
                      #{i.id} · {i.subject}
                    </b>
                    <Status value={i.status} />
                  </div>
                  <p>{i.description}</p>
                  {writable && (
                    <select
                      aria-label="Ticket status"
                      value={i.status}
                      onChange={(e) =>
                        send(
                          "/tickets/" + i.id,
                          {
                            subject: i.subject,
                            description: i.description,
                            status: e.target.value,
                          },
                          "PUT",
                        )
                      }
                    >
                      {["open", "in_progress", "closed"].map((s) => (
                        <option value={s} key={s}>
                          {nice(s)}
                        </option>
                      ))}
                    </select>
                  )}
                </article>
              ))}
            </>
          )}
          {page === "Audit" &&
            rows.map((i) => (
              <details key={i.id}>
                <summary>
                  <CheckCircle2 size={16} />
                  {nice(i.action)}
                  <small>{new Date(i.created * 1000).toLocaleString()}</small>
                </summary>
                <p>
                  Actor · {i.actor}
                  <br />
                  Record · {i.target}
                </p>
                <pre>{JSON.stringify(i.details, null, 2)}</pre>
              </details>
            ))}
          {!busy && !rows.length && !["Ask", "Invites", "Insights"].includes(page) && (
            <div className="empty">No records to display.</div>
          )}
        </section>
      </main>
    </div>
  );
}
function App() {
  const [session, set] = useState(null);
  return session ? (
    <Workspace session={session} exit={() => set(null)} />
  ) : (
    <Login done={set} />
  );
}
createRoot(document.getElementById("root")).render(<App />);
