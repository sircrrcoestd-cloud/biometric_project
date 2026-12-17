import React, { useState, useEffect, useRef } from "react";
import { readRoute, routeUrl, navigate } from "./navigation";
import {
  LayoutDashboard,
  Users,
  UserPlus,
  Building2,
  ClipboardList,
  Fingerprint,
  Settings,
  LogOut,
  Search,
  ChevronRight,
  ArrowUpRight,
  Plus,
  Upload,
  Check,
  GraduationCap,
  Briefcase,
  House,
  CheckCircle2,
  AlertCircle,
  RefreshCw,
  Download,
  Menu,
  X,
  ShieldCheck,
  ArrowLeft,
  CalendarDays,
} from "lucide-react";

async function api(path, options = {}) {
  const response = await fetch("/api" + path, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      "X-Campus-Request": "1",
      ...options.headers,
    },
  });
  let data = await response.json();
  if (!response.ok)
    throw new Error(
      Array.isArray(data.detail)
        ? data.detail
            .map((x) => x.loc.slice(1).join(" ") + ": " + x.msg)
            .join(" · ")
        : data.detail || "Request failed",
    );
  return data;
}
const deviceLabel = d => d?.nickname ? `${d.nickname} — ${d.serial || d.device_sn}` : (d?.serial || d?.device_sn || 'No device assigned');
const designations = ['Correspondent','Principal','Vice Principal','Dean','HOD','Professor','Associate Professor','Assistant Professor','Lecturer','Lab Assistant','Lab Technician','Librarian','Administrative Officer','Office Assistant','Accountant','Warden','Attender','Security Guard','Driver','Housekeeping'];
const residenceNames = {
  day_scholar: "Day scholar",
  boys_hostel: "Boys hostel",
  girls_hostel: "Girls hostel",
};

function DeviceTemplateSync({ serial }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const path = "/devices/" + encodeURIComponent(serial) + "/template-sync";
  useEffect(() => {
    let active = true;
    const read = async () => {
      try { const value = await api(path); if (active) { setData(value); setError(""); } }
      catch (e) { if (active) setError(e.message); }
    };
    read();
    const timer = setInterval(read, 15000);
    return () => { active = false; clearInterval(timer); };
  }, [path]);
  async function update(retry = false) {
    if (!retry && !data.enabled && !window.confirm("Enable delivery for users explicitly assigned to this device? Confirm this is your device, its connection is protected, and existing device PINs belong to the same people.")) return;
    setBusy(true); setError("");
    try {
      await api(path + (retry ? "/retry" : ""), { method: retry ? "POST" : "PUT", ...(retry ? {} : { body: JSON.stringify({enabled: !data.enabled}) }) });
      setData(await api(path));
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }
  return <div className="device-template-sync">
    <div className="sync-heading"><h4>Fingerprint delivery</h4>{data && <span className={'badge ' + (data.enabled ? 'green' : 'amber')}>{data.enabled ? 'Enabled' : 'Paused'}</span>}</div>
    {error && <p role="alert">{error}</p>}
    {!data ? <p>Loading delivery status…</p> : <>
      <div className="sync-metrics">{[['pending','Queued'],['sent','Sent'],['confirmed','Installed'],['failed','Failed']].map(([key,label]) => <div key={key} className={'sync-metric ' + key}><b>{data.counts[key]}</b><span>{label}</span></div>)}</div>
      <p className={'sync-status ' + data.status} role="status">{data.message}</p>
      <div className="sync-actions"><button className="secondary" disabled={busy} onClick={() => update()}>{data.enabled ? "Pause delivery" : "Enable delivery"}</button>
        {data.enabled && data.counts.failed > 0 && <button className="secondary" disabled={busy} onClick={() => update(true)}>Retry failed</button>}
      </div>
      <details className="sync-details" open={data.counts.failed > 0}><summary>Delivery details & settings</summary>
        <p>{data.eligible ?? 0} eligible templates · Last check: {data.last_sync_check ? new Date(data.last_sync_check).toLocaleString() : 'Waiting for receiver'}</p>
        <p>Select destinations in <a href="#/users">User directory</a> → Edit user. Installed means the device accepted the template; verify with a physical scan. Pausing does not remove existing fingerprints.</p>
        {data.items.length > 0 ? <div className="sync-table-wrap"><table><thead><tr><th>User</th><th>Finger</th><th>Delivery</th></tr></thead><tbody>
          {data.items.map(item => <tr key={`${item.user_id}-${item.finger_id}`}><td>{item.name || item.user_id}</td><td>{fingerName(item.finger_id)}</td><td>{item.state === 'confirmed' ? 'Installed' : item.state}{item.result && item.result !== '0' ? ` (${item.result})` : ''}</td></tr>)}
        </tbody></table></div> : <p>No deliveries yet.</p>}
      </details>
    </>}
  </div>;
}
const typeNames = {
  student: "Student",
  teaching: "Teaching staff",
  non_teaching: "Non-teaching staff",
};
const fingerOptions = [
  { id: 0, name: "Left little", hand: "left" },
  { id: 1, name: "Left ring", hand: "left" },
  { id: 2, name: "Left middle", hand: "left" },
  { id: 3, name: "Left index", hand: "left" },
  { id: 4, name: "Left thumb", hand: "left" },
  { id: 5, name: "Right thumb", hand: "right" },
  { id: 6, name: "Right index", hand: "right" },
  { id: 7, name: "Right middle", hand: "right" },
  { id: 8, name: "Right ring", hand: "right" },
  { id: 9, name: "Right little", hand: "right" },
];
const fingerName = (id) => fingerOptions.find((finger) => finger.id === id)?.name || `Finger ${id + 1}`;
function FingerHandGraphic({ hand, selected, saved, disabled, onSelect }) {
  const left = hand === "left";
  const fingers = left ? fingerOptions.slice(0, 5) : fingerOptions.slice(5).reverse();
  const fingerPaths = [
    "M24 54 Q23 41 36 40 Q49 40 49 53 L48 104 Q48 116 35 116 Q23 116 23 104 Z",
    "M58 28 Q58 15 72 15 Q86 15 85 29 L81 101 Q80 114 67 113 Q54 112 55 100 Z",
    "M96 24 Q97 10 111 12 Q125 14 123 28 L114 107 Q113 120 99 118 Q86 116 88 103 Z",
    "M137 57 Q141 44 154 48 Q167 52 162 65 L143 124 Q139 137 126 133 Q113 129 118 116 Z",
    "M150 169 L185 146 Q196 139 204 150 Q212 162 201 170 L168 194 Q157 202 149 191 Q141 179 150 169 Z",
  ];
  const labels = [[36,82],[70,70],[106,71],[140,94],[177,174]];
  return (
    <div className={'hand-graphic ' + hand}>
      <span className="finger-hand-title">{left ? "Left hand" : "Right hand"}</span>
      <svg viewBox="0 0 230 250" role="group" aria-label={`${left ? "Left" : "Right"} hand finger selection`}>
        <g transform={left ? undefined : "translate(230 0) scale(-1 1)"}>
          <path className="palm" d="M31 138 C47 126 73 128 95 134 C122 139 137 150 136 170 C135 185 123 204 114 223 C108 236 92 239 69 237 C42 236 29 226 24 209 C17 183 14 153 31 138Z" />
          {fingerPaths.map((path, index) => {
            const option = fingers[index];
            const active = selected === option.id;
            const isSaved = saved.includes(option.id);
            return <g key={option.id} className={'finger-shape ' + (active ? 'active' : '') + (isSaved ? 'saved' : '') + (disabled ? ' disabled' : '')} onClick={() => !disabled && onSelect(option.id)} role="button" tabIndex={disabled ? -1 : 0} aria-disabled={disabled} aria-pressed={active} aria-label={`${option.name}, device finger ${option.id}${isSaved ? ', saved; select to replace' : ''}`} onKeyDown={(event) => { if ((event.key === 'Enter' || event.key === ' ') && !disabled) { event.preventDefault(); onSelect(option.id); } }}>
              <path d={path} />
              <text x={labels[index][0]} y={labels[index][1]} transform={left ? undefined : `translate(${labels[index][0] * 2} 0) scale(-1 1)`} textAnchor="middle">{option.id}</text>
            </g>;
          })}
        </g>
      </svg>
    </div>
  );
}
const departments = [
  "B.Tech - CIVIL ENGINEERING",
  "B.Tech - COMPUTER SCIENCE AND ENGINEERING",
  "B.Tech - CSE (ARTIFICIAL INTELLIGENCE AND DATA SCIENCE)",
  "B.Tech - CSE (ARTIFICIAL INTELLIGENCE AND MACHINE LEARNING)",
  "B.Tech - CSE (CYBER SECURITY)",
  "B.Tech - ELECTRICAL AND ELECTRONICS ENGINEERING",
  "B.Tech - ELECTRONICS AND COMMUNICATION ENGINEERING",
  "B.Tech - INFORMATION TECHNOLOGY",
  "B.Tech - MECHANICAL ENGINEERING",
  "PG-MBA",
];
const empty = {
  user_id: "",
  registration_number: "",
  name: "",
  roll_number: "",
  person_type: "student",
  department: "",
  designation: "",
  mobile: "",
  email: "",
  gender: "",
  joining_date: "",
  card_number: "",
  unique_id: "",
  residence: "day_scholar",
  room_number: "",
  active: true,
  photo: null,
  device_sn: "",
};
const today = () => new Date().toLocaleDateString("en-CA");
const Icon = ({ icon: I, ...props }) => (
  <I size={19} strokeWidth={1.7} {...props} />
);
export default function App() {
  const [auth, setAuth] = useState(null),
    [loading, setLoading] = useState(true),
    [route, setRoute] = useState(() => readRoute()),
    [overview, setOverview] = useState({
      stats: {},
      departments: [],
      devices: [],
    }),
    [notice, setNotice] = useState(""),
    [error, setError] = useState(""),
    [mobile, setMobile] = useState(false),
    [editing, setEditing] = useState(null),
    [revision, setRevision] = useState(0);
  const view = route.page;
  const editId = view === 'register' ? route.params.get('user') : null;
  const refreshSource = view === 'register' && route.params.get('source') === 'latest';
  const [editLoading, setEditLoading] = useState(false);
  useEffect(() => {
    const changed = () => { setRoute(readRoute()); setMobile(false); setError(''); };
    window.addEventListener('hashchange', changed);
    if (!window.location.hash) history.replaceState(null, '', routeUrl('dashboard'));
    return () => window.removeEventListener('hashchange', changed);
  }, []);
  useEffect(() => {
    let active = true;
    setEditing(null);
    if (!auth || !editId) { setEditLoading(false); return; }
    setEditLoading(true);
    api('/users/' + encodeURIComponent(editId) + (refreshSource ? '?refresh_source=true' : '')).then(value => { if (active) setEditing(value); })
      .catch(e => { if (active) setError(e.message); })
      .finally(() => { if (active) setEditLoading(false); });
    return () => { active = false; };
  }, [auth, editId, refreshSource]);
  async function refresh() {
    try {
      setOverview(await api("/overview"));
    } catch (e) {
      setError(e.message);
    }
  }
  useEffect(() => {
    api("/session")
      .then(setAuth)
      .catch(() => {})
      .finally(() => setLoading(false));
  }, []);
  useEffect(() => {
    if (auth) {
      refresh();
      const t = setInterval(refresh, 15000);
      return () => clearInterval(t);
    }
  }, [auth, revision]);
  useEffect(() => {
    if (notice) {
      const t = setTimeout(() => setNotice(""), 7000);
      return () => clearTimeout(t);
    }
  }, [notice]);
  const go = (page, params = {}) => {
    navigate(page, params);
    setMobile(false);
    setError("");
    if (page !== "register") setEditing(null);
  };
  async function edit(id) {
    go('register', {user:id});
  }
  if (loading)
    return (
      <div className="loading">
        <Fingerprint size={38} />
        <p>Opening your campus workspace…</p>
      </div>
    );
  if (!auth) return <Login onLogin={setAuth} />;
  const nav = [
    ["dashboard", "Overview", LayoutDashboard],
    ["register", "Register user", UserPlus],
    ["users", "User directory", Users],
    ["departments", "Departments", Building2],
    ["reports", "Attendance reports", ClipboardList],
    ["devices", "Biometric devices", Fingerprint],
  ];
  return (
    <div className="app">
      <aside className={mobile ? "sidebar open" : "sidebar"}>
        <div className="brand">
          <span className="brand-icon">
            <Fingerprint size={26} />
          </span>
          <div>
            campus<span>ATTENDANCE MANAGER</span>
          </div>
        </div>
        <div className="workspace">
          <img src="/college-logo.png" alt="College logo" />
          <div>
            College workspace<small>Administration</small>
          </div>
          <ShieldCheck size={17} />
        </div>
        <p className="nav-label">WORKSPACE</p>
        <nav>
          {nav.map(([id, label, I]) => (
            <a
              key={id}
              className={view === id ? "nav active" : "nav"}
              href={routeUrl(id)}
              aria-current={view === id ? 'page' : undefined}
            >
              <Icon icon={I} />
              {label}
              {view === id && <span className="nav-dot" />}
            </a>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <div className="phase">
            <span className="pulse" /> Registration phase
            <p>Build a complete campus directory, one profile at a time.</p>
          </div>
          <button className="nav" onClick={() => go("settings")}>
            <Settings size={18} />
            Attendance settings
          </button>
          <div className="admin-profile">
            <div className="avatar dark">AD</div>
            <div>
              Administrator<small>Campus admin</small>
            </div>
            <button
              className="icon-button"
              aria-label="Sign out"
              onClick={async () => {
                try {
                  await api("/logout", { method: "POST" });
                  setAuth(null);
                } catch (e) {
                  setError(e.message);
                }
              }}
            >
              <LogOut size={18} />
            </button>
          </div>
        </div>
      </aside>
      <div className="main-shell">
        <header className="topbar">
          <button
            className="icon-button mobile-menu"
            onClick={() => setMobile(!mobile)}
            aria-label="Toggle navigation"
          >
            <Menu />
          </button>
          <span className="college-brand"><b>SIR C R REDDY COLLEGE OF ENGINEERING</b><small>Autonomous</small></span>
          <div className="top-right">
            <span className="admin-badge">
              <ShieldCheck size={14} /> Admin workspace
            </span>
            <div className="avatar">AD</div>
          </div>
        </header>
        <main>
          {notice && (
            <div role="status" className="toast">
              <CheckCircle2 size={19} />
              {notice}
              <button onClick={() => setNotice("")} aria-label="Dismiss">
                <X size={16} />
              </button>
            </div>
          )}
          {error && (
            <div role="alert" className="error">
              <AlertCircle size={18} />
              {error}
            </div>
          )}
          {view === 'register' && editId && editLoading && <p role="status">Loading user profile…</p>}
          {view === "register" && (!editId || (editing?.user_id === editId && !editLoading)) && (
            <Registration
              key={editing?.user_id || "new"}
              editing={editing}
              onRetrieve={(id, restored) => {
                setNotice(restored ? 'Profile retrieved with its existing SIMS ID. Activate it, select devices and enroll fingerprints again.' : 'Existing profile retrieved. Review the latest details and save changes.');
                go('register', {user:id, source:'latest'});
              }}
              overview={overview}
              onCancel={() => {
                setEditing(null);
                go("users");
              }}
              onSaved={() => {
                setNotice(
                  editing
                    ? "Profile updated successfully."
                    : "Profile saved. Open Enroll fingerprint in the directory to check device sync and request a scan.",
                );
                setEditing(null);
                setRevision((r) => r + 1);
                go("users");
              }}
            />
          )}
          {view === "users" && (
            <Directory
              key={route.params.get('department') || 'all'}
              initialDepartment={route.params.get('department') || ''}
              overview={overview}
              onEdit={edit}
              onNew={() => {
                setEditing(null);
                go("register");
              }}
              revision={revision}
            />
          )}
          {view === "dashboard" && (
            <>
              <PageTitle
                eyebrow="YOUR CAMPUS AT A GLANCE"
                title="A clearer view of your campus."
                subtitle="Registration and identity management, all in one place."
              />
              <Stats stats={overview.stats} />
              <div className="dashboard-grid">
                <section className="panel welcome">
                  <span className="tag">START WITH THE PEOPLE</span>
                  <h2>
                    Every attendance record
                    <br />
                    starts with a verified identity.
                  </h2>
                  <p>
                    Create student and staff profiles, assign a department and
                    connect each person to their biometric ID.
                  </p>
                  <button className="primary" onClick={() => go("register")}>
                    <Plus size={17} />
                    Register a user
                  </button>
                </section>
                <section className="panel">
                  <h3>Registration checklist</h3>
                  {[
                    "Create a complete user profile",
                    "Select the connected biometric device",
                    "Enroll the fingerprint on the device",
                    "Verify the first attendance punch",
                  ].map((x, i) => (
                    <div className="checklist" key={x}>
                      <span>{i + 1}</span>
                      {x}
                    </div>
                  ))}
                </section>
              </div>
              {overview.stats.unmatched > 0 && (
                <div className="info">
                  <AlertCircle size={20} />
                  <div>
                    <b>
                      {overview.stats.unmatched} unregistered biometric IDs have
                      attendance records
                    </b>
                    <p>
                      Open attendance reports to identify them. Register each
                      person using the same biometric ID to connect their
                      history.
                    </p>
                    <button
                      className="text-button"
                      onClick={() => go("reports")}
                    >
                      Review attendance <ArrowUpRight size={15} />
                    </button>
                  </div>
                </div>
              )}
            </>
          )}
          {view === "departments" && (
            <>
              <PageTitle
                eyebrow="CAMPUS ORGANIZATION"
                title="Departments"
                subtitle="Departments are created when you assign them to a user."
              />
              <div className="department-grid">
                {overview.departments.map((d) => (
                  <section className="panel" key={d.department}>
                    <div className="round-icon">
                      <Building2 />
                    </div>
                    <h3>{d.department}</h3>
                    <p>
                      {d.total} registered {d.total === 1 ? "user" : "users"}
                    </p>
                    <button className="text-button" onClick={() => go("users", {department:d.department})}>
                      Open user directory <ArrowUpRight size={16} />
                    </button>
                  </section>
                ))}
              </div>
              {!overview.departments.length && (
                <Empty
                  icon={Building2}
                  title="Your departments will appear here"
                  text="Register the first user and enter their department to get started."
                  action={() => go("register")}
                  actionText="Register a user"
                />
              )}
            </>
          )}
          {view === "reports" && <Reports overview={overview} />}
          {view === "devices" && (
            <>
              <PageTitle
                eyebrow="BIOMETRIC CONNECTION"
                title="Biometric devices"
                subtitle="Check when each machine last requested commands from the server."
              />
              <div className="device-summary-strip"><span><b>{overview.devices.length}</b> devices</span><span><b>{overview.devices.filter(d => d.poll_age != null && d.poll_age <= 90).length}</b> checking for commands</span><span>Delivery status refreshes every 15 seconds</span></div>
              <div className="device-grid">
                {overview.devices.map((d) => (
                  <section className="panel" key={d.serial}>
                    <div className="round-icon">
                      <Fingerprint />
                    </div>
                    <DeviceNickname device={d} onSaved={refresh} />
                    <PollingStatus device={d} />
                    <label className="device-mode-label">Punch role
                      <select value={d.attendance_mode || "device_status"} onChange={async (e) => {
                        try { await api("/devices/" + encodeURIComponent(d.serial) + "/mode", {method:"PUT", body:JSON.stringify({mode:e.target.value})}); await refresh(); setNotice("Device punch role updated"); }
                        catch (error) { setError(error.message); }
                      }}>
                        <option value="device_status">Use device status code</option>
                        <option value="checkin">Check-in only</option>
                        <option value="checkout">Check-out only</option>
                      </select>
                    </label>
                    <p className="device-mode-note">This labels new punches in reports. The scanner still decides whether a fingerprint matches.</p>
                    <p>Last contact</p>
                    <p>{new Date(d.last_seen).toLocaleString()}</p>
                    <DeviceTemplateSync serial={d.serial} />
                  </section>
                ))}
              </div>
              <DeviceRegistration onSaved={refresh} onNotice={setNotice} onError={setError} />
              {!overview.devices.length && (
                <Empty
                  icon={Fingerprint}
                  title="Waiting for your biometric device"
                  text="Once the device connects to this backend, you can select it during registration. Existing attendance remains available."
                />
              )}
              <div className="info">
                <ShieldCheck />
                <div>
                  <b>Registration is confirmed by the device</b>
                  <p>
                    Pending means queued, sent means awaiting acknowledgment,
                    and confirmed means the device accepted the user details.
                    Use Enroll fingerprint in the user directory to request a
                    scan on a compatible device.
                  </p>
                </div>
              </div>
            </>
          )}
          {view === "settings" && (
            <>
              <PageTitle
                eyebrow="NEXT PHASE"
                title="Attendance rules"
                subtitle="College and hostel schedules will be configured separately."
              />
              <section className="panel settings-panel">
                <CalendarDays size={40} />
                <h2>Let's get the directory ready first.</h2>
                <p>
                  Starting time, closing time, hostel curfews, grace periods,
                  holidays and absence rules are awaiting configuration. Raw
                  check-in, check-out, break and overtime records can already be
                  viewed and exported.
                </p>
                <span className="badge amber">Timing rules not configured</span>
              </section>
            </>
          )}
          <footer>SIR C R REDDY COLLEGE OF ENGINEERING · Autonomous <span>Developed by CSE-Cyber Security · sircrrcoestd.in</span></footer>
        </main>
      </div>
    </div>
  );
}
function DeviceNickname({ device, onSaved }) {
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(device.nickname || '');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  return <div className="device-name">
    <h3>{device.nickname || 'Unnamed device'}</h3><small className="mono">— {device.serial}</small>
    <p className="device-mode-note">Names are optional. Synchronization uses the device serial shown above.</p>
    {!editing ? <button className="secondary" onClick={() => { setName(device.nickname || ''); setEditing(true); }}>{device.nickname ? 'Edit name' : 'Add name'}</button> :
      <form onSubmit={async e => {
        e.preventDefault(); setBusy(true); setError('');
        try { await api('/devices/' + encodeURIComponent(device.serial) + '/name', {method:'PUT',body:JSON.stringify({nickname:name})}); await onSaved(); setEditing(false); }
        catch (e) { setError(e.message); } finally { setBusy(false); }
      }}>
        <label>Device nickname<input autoFocus maxLength={80} value={name} onChange={e => setName(e.target.value)} placeholder="Main gate — entrance" /></label>
        <button className="secondary" disabled={busy}>Save name</button>
        <button type="button" className="text-button" disabled={busy} onClick={() => setEditing(false)}>Cancel</button>
      </form>}
    {error && <p className="error" role="alert">{error}</p>}
  </div>;
}
function DeviceRegistration({ onSaved, onNotice, onError }) {
  const [serial, setSerial] = useState("");
  const [nickname, setNickname] = useState('');
  const [mode, setMode] = useState("device_status");
  const [busy, setBusy] = useState(false);
  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    try {
      await api("/devices", { method: "POST", body: JSON.stringify({ serial: serial.trim(), mode, nickname }) });
      setSerial("");
      setNickname('');
      setMode("device_status");
      onNotice("Device added. It will show live status after its first connection.");
      await onSaved();
    } catch (error) {
      onError(error.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="panel device-add-panel">
      <div>
        <p className="eyebrow">ADD DEVICE</p>
        <h3>Connect another biometric machine</h3>
        <p className="device-mode-note">Enter the device serial exactly as shown on the machine. The device must point to this server before it can receive commands.</p>
      </div>
      <form className="device-add-form" onSubmit={submit}>
        <label>Device serial<input required pattern="[A-Za-z0-9_-]+" maxLength={50} value={serial} onChange={(e) => setSerial(e.target.value)} placeholder="e.g. CJOU201260055" /></label>
        <label>Nickname (optional)<input maxLength={80} value={nickname} onChange={e => setNickname(e.target.value)} placeholder="Main gate entrance" /></label>
        <label>Punch role<select value={mode} onChange={(e) => setMode(e.target.value)}>
          <option value="device_status">Use device status code</option>
          <option value="checkin">Check-in only</option>
          <option value="checkout">Check-out only</option>
        </select></label>
        <button className="primary" disabled={busy}>{busy ? "Adding…" : "Add device"}</button>
      </form>
    </section>
  );
}
function PageTitle({ eyebrow, title, subtitle, children }) {
  return (
    <div className="page-title">
      <div>
        <p className="eyebrow">{eyebrow}</p>
        <h1>{title}</h1>
        <p className="subtitle">{subtitle}</p>
      </div>
      {children}
    </div>
  );
}
function Stats({ stats }) {
  return (
    <div className="stats">
      {[
        ["Total registered", stats.total, Users],
        ["Students", stats.students, GraduationCap],
        ["Hostel residents", stats.hostel, House],
        ["Active profiles", stats.active, CheckCircle2],
      ].map(([label, value, I]) => (
        <div className="stat" key={label}>
          <span>
            {label}
            <Icon icon={I} />
          </span>
          <strong>{Number(value || 0).toLocaleString()}</strong>
        </div>
      ))}
    </div>
  );
}
function Empty({ icon: I, title, text, action, actionText }) {
  return (
    <div className="empty panel">
      <span className="empty-icon">
        <I size={30} />
      </span>
      <h3>{title}</h3>
      <p>{text}</p>
      {action && (
        <button className="primary" onClick={action}>
          <Plus size={16} />
          {actionText}
        </button>
      )}
    </div>
  );
}
function Login({ onLogin }) {
  const [username, setUsername] = useState("admin"),
    [password, setPassword] = useState(""),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  return (
    <div className="login-page">
      <div className="login-story">
        <div className="brand">
          <Fingerprint size={34} />
          <div>
            campus<span>ATTENDANCE MANAGER</span>
          </div>
        </div>
        <div>
          <span className="tag">YOUR PEOPLE. ONE WORKSPACE.</span>
          <h1>
            A connected campus
            <br />
            begins here.
          </h1>
          <p>
            Thoughtful registration. Clear identities.
            <br />
            Attendance you can follow.
          </p>
        </div>
        <small>College administration · Student & staff management</small>
      </div>
      <div className="login-form">
        <img src="/college-logo.png" alt="College logo" />
        <p className="eyebrow">ADMINISTRATOR ACCESS</p>
        <h1>Welcome back.</h1>
        <p className="subtitle">Sign in to your campus workspace.</p>
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            setBusy(true);
            setError("");
            try {
              onLogin(
                await api("/login", {
                  method: "POST",
                  body: JSON.stringify({ username, password }),
                }),
              );
            } catch (e) {
              setError(e.message);
            } finally {
              setBusy(false);
            }
          }}
        >
          <label>
            Username
            <input
              autoComplete="username"
              required
              value={username}
              onChange={(e) => setUsername(e.target.value)}
            />
          </label>
          <label>
            Password
            <input
              autoComplete="current-password"
              required
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>
          {error && (
            <div className="error" role="alert">
              {error}
            </div>
          )}
          <button className="primary" disabled={busy}>
            {busy ? "Signing in…" : "Sign in to workspace"}
            <ArrowUpRight size={18} />
          </button>
        </form>
        <p className="login-note">
          <ShieldCheck size={15} /> Authorized administrators only
        </p>
      </div>
    </div>
  );
}
function StudentLookup({ personType, linkedId, onSelect, onClear, onRetrieve }) {
  const [query, setQuery] = useState('');
  const [items, setItems] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const student = personType === 'student';
  const subject = student ? 'student' : personType === 'teaching' ? 'teaching staff member' : 'non-teaching staff member';
  async function search() {
    setBusy(true); setError(''); setItems(null);
    try {
      const params = new URLSearchParams({q:query.trim(),person_type:personType});
      const [biometric, source] = await Promise.allSettled([
        api('/profile-lookup?' + params), api((student ? '/student-registry?' : '/staff-registry?') + params)
      ]);
      const existing = biometric.status === 'fulfilled' ? biometric.value.items : [];
      const records = source.status === 'fulfilled' ? source.value.items : [];
      const linkedRecords = new Map(records.filter(item => item.linked_user_id).map(item => [item.linked_user_id,item]));
      const ids = new Set(existing.map(item => item.linked_user_id));
      setItems([...existing.map(item => ({...item,...linkedRecords.get(item.linked_user_id)})), ...records.filter(item => !ids.has(item.linked_user_id))]);
      if (biometric.status === 'rejected' || source.status === 'rejected') setError('Some records could not be searched. ' + (biometric.reason?.message || source.reason?.message || 'Please retry.'));
    }
    catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }
  async function retrieve(item) {
    if (item.deleted && !window.confirm('Retrieve this deleted profile with the same SIMS ID? Its fingerprints were erased. Activate the profile, select devices and enroll again after retrieval.')) return;
    setBusy(true); setError('');
    try { const result = await api('/users/' + encodeURIComponent(item.linked_user_id) + '/retrieve', {method:'POST'}); onRetrieve(result.user_id, result.restored); }
    catch (e) { setError(e.message); } finally { setBusy(false); }
  }
  return <section className="panel registry-lookup">
    <div><p className="eyebrow">{student ? 'STUDENT' : 'STAFF'} RECORDS</p><h3>Find a {subject}</h3>
      <p>Search existing biometric profiles and college records. Retrieve a linked profile to keep its SIMS ID and attendance history.</p>
      {!student && <p>Choose the correct staff type above. Review department, unique ID and designation before saving.</p>}</div>
    {linkedId ? <div><p className="badge green">Student record selected</p>{onClear && <button type="button" className="text-button" onClick={onClear}>Reset selection</button>}</div> : <>
      <div className="registry-search"><label>{student ? 'Registration number, unique ID or name' : 'Employee ID or name'}
        <input value={query} maxLength={120} onChange={e => setQuery(e.target.value)} onKeyDown={e => { if(e.key === 'Enter') { e.preventDefault(); if(query.trim().length >= 3 && !busy) search(); } }} />
      </label><button type="button" className="secondary" disabled={busy || query.trim().length < 3} onClick={search}><Search size={16}/>{busy ? 'Searching…' : student ? 'Find student' : 'Find staff'}</button></div>
      {error && <p role="alert" className="error">{error}</p>}
      {items?.length === 0 && <p role="status">No matching record. Check the ID or continue with manual registration.</p>}
      {items?.length > 0 && <div className="registry-results">{items.map(item => <div className="registry-result" key={item.linked_user_id || item.railway_student_id || item.roll_number}>
        <div><strong>{item.name || 'Unnamed profile'}</strong><small>{item.registration_number || item.roll_number} · {item.department || 'Choose department'} · {item.unique_id}</small>
          {item.linked_sims_id && <small>{item.deleted ? 'Deleted profile' : 'Linked profile'} · {item.linked_sims_id}</small>}
        </div>
        <button type="button" className="secondary" disabled={busy || (!item.linked_user_id && (!!item.linked_sims_id || (student && (!item.registration_number || !item.unique_id))))} onClick={() => item.linked_user_id ? retrieve(item) : onSelect(item)}>{item.linked_user_id ? 'Retrieve' : item.linked_sims_id ? 'Linked profile not found' : student ? 'Use this student' : 'Use this staff member'}</button>
      </div>)}</div>}
    </>}
  </section>;
}
function DeviceIdentity({ user }) {
  const [state, setState] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const path = '/users/' + encodeURIComponent(user.user_id) + '/device-id';
  useEffect(() => {
    let active = true;
    const read = async () => {
      try { const value = await api(path); if (active) { setState(value); setError(''); } }
      catch(e) { if (active) setError(e.message); }
    };
    read(); const timer = setInterval(read, 5000);
    return () => { active = false; clearInterval(timer); };
  }, [path]);
  async function start(retry = false) {
    if (!retry && !window.confirm('Install this student under the saved registration number on the enrollment and selected devices? Each device must acknowledge the new profile and fingerprints before its old numeric ID is removed. Attendance and SIMS ID will be retained.')) return;
    setBusy(true); setError('');
    try { setState(await api(path + (retry ? '/retry' : ''), {method:'POST'})); }
    catch(e) { setError(e.message); } finally { setBusy(false); }
  }
  return <div className="device-identity-status">
    <p><strong>Device User ID: {state?.device_pin || user.device_pin || user.user_id}</strong></p>
    {state && state.device_pin !== state.registration_number && <>
      <p>This profile still uses its older device ID. Save the correct registration number and device selections first, then migrate it below.</p>
      <button type="button" className="secondary" disabled={busy || state.in_progress} onClick={() => start()}>Use registration number on devices</button>
    </>}
    {state?.in_progress && <p role="status">Device ID migration is in progress. Wait for each device to acknowledge installation and old-ID removal before editing or enrolling again.</p>}
    {state?.complete && <p role="status">Devices acknowledged the new registration-number identity and removal of the old ID. Test the fingerprint on each device.</p>}
    {state?.items.length > 0 && <details open={state.in_progress}><summary>Device ID migration details</summary>
      <ul className="removal-devices">{state.items.map(row => <li key={row.id}><strong>{deviceLabel(row)}</strong><span>{({pin_profile:'Install registration ID',pin_template:'Install fingerprint',pin_delete:'Remove old ID'})[row.kind]}{row.finger_id != null ? ` (${fingerName(row.finger_id)})` : ''}: {row.state === 'held' ? 'Waiting for previous step' : row.state}{row.result && row.result !== '0' ? ` · Device code ${row.result}` : ''}</span></li>)}</ul>
      {state.items.some(row => ['failed','sent'].includes(row.state)) && <><p>Retry resends failed commands and commands awaiting acknowledgement for more than two minutes.</p><button type="button" className="secondary" disabled={busy} onClick={() => start(true)}>Retry ID migration</button></>}
    </details>}
    {error && <p className="error" role="alert">{error}</p>}
  </div>;
}

function Registration({ editing, overview, onSaved, onCancel, onRetrieve }) {
  const [otherDesignation, setOtherDesignation] = useState(Boolean(editing?.designation && !designations.includes(editing.designation)));
  const [data, setData] = useState({
      ...empty,
      ...editing,
      sync_devices: editing?.sync_devices || [],
      active: editing ? !!editing.active : true,
    }),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const set = (key, value) => setData((d) => ({ ...d, [key]: value }));
  const field = (key, label, props = {}) => (
    <label>
      {label}
      {props.required && <em> *</em>}
      <input
        value={data[key] || ""}
        readOnly={!!data.railway_student_id && ['registration_number','unique_id'].includes(key)}
        onChange={(e) => set(key, e.target.value)}
        {...props}
      />
    </label>
  );
  const requiredFields = data.person_type === "student"
    ? ["name", "registration_number", "department", "unique_id", ...(['boys_hostel','girls_hostel'].includes(data.residence) ? ['room_number'] : [])]
    : ["name", "roll_number", "department", "designation", "unique_id"];
  const completed = requiredFields.filter((k) => data[k]).length;
  async function photo(file) {
    if (!file) return;
    if (
      !["image/jpeg", "image/png"].includes(file.type) ||
      file.size > 2000000
    ) {
      setError("Choose a JPG or PNG photo smaller than 2 MB.");
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      set("photo", reader.result);
      setError("");
    };
    reader.readAsDataURL(file);
  }
  return (
    <>
      <PageTitle
        eyebrow="REGISTRATION & IDENTITY"
        title={
          editing ? "Edit user profile" : "A new face. A complete profile."
        }
        subtitle="Register students and staff with the details that keep your campus connected."
      >
        <button className="secondary" type="button" onClick={onCancel}>
          <Users size={17} />
          View directory
        </button>
      </PageTitle>
      <div className="registration-layout">
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            setBusy(true);
            setError("");
            try {
              await api("/users" + (editing ? "/" + editing.user_id : ""), {
                method: editing ? "PUT" : "POST",
                body: JSON.stringify({
                  ...data,
                  joining_date: data.joining_date || null,
                  device_sn: data.device_sn || null,
                }),
              });
              onSaved();
            } catch (e) {
              setError(e.message);
              window.scrollTo({ top: 0, behavior: "smooth" });
            } finally {
              setBusy(false);
            }
          }}
        >
          <section className="panel account-type">
            <div>
              <h3>Who are you registering?</h3>
              <p>Choose a profile type to get started.</p>
            </div>
            <div className="type-options">
              {Object.entries(typeNames).map(([value, label]) => (
                <button
                  type="button"
                  key={value}
                  disabled={!!data.railway_student_id && value !== 'student'}
                  onClick={() => set("person_type", value)}
                  className={
                    data.person_type === value
                      ? "type-option selected"
                      : "type-option"
                  }
                >
                  <Icon
                    icon={value === "student" ? GraduationCap : Briefcase}
                  />
                  {label}
                  <span className="radio">
                    {data.person_type === value && <span />}
                  </span>
                </button>
              ))}
            </div>
          </section>
          <StudentLookup key={data.person_type} personType={data.person_type} onRetrieve={onRetrieve} linkedId={data.railway_student_id} onClear={!editing?.railway_student_id ? () => setData(current => ({...current,...empty,...editing,sync_devices:current.sync_devices,railway_student_id:null})) : undefined} onSelect={student => {
            const {linked_sims_id, ...fields} = student;
            setData(current => ({...current, ...fields}));
          }} />
          {editing && data.person_type === 'student' && !data.source_refreshed && <button type="button" className="secondary" onClick={() => onRetrieve(editing.user_id, false)}>Refresh student details</button>}
          {data.source_message && <p className="info" role="status">{data.source_message}</p>}
          <section className="panel form-panel">
            <Section
              number="01"
              title="Personal information"
              text="The essentials that help identify this person."
            />
            <div className="photo-row">
              <div className="photo-preview">
                {data.photo ? (
                  <img src={data.photo} alt="Profile preview" />
                ) : (
                  <Users size={30} />
                )}
              </div>
              <div>
                <b>Profile photo (optional)</b>
                <p>A clear, front-facing photo. JPG or PNG, up to 2 MB.</p>
                <label className="upload-button">
                  <Upload size={14} />
                  Upload photo
                  <input
                    type="file"
                    accept="image/jpeg,image/png"
                    onChange={(e) => photo(e.target.files[0])}
                  />
                </label>
                {data.photo && (
                  <button
                    className="text-button remove-photo"
                    type="button"
                    onClick={() => set("photo", null)}
                  >
                    Remove
                  </button>
                )}
              </div>
            </div>
            <div className="form-grid">
              {field("name", "Full name", {
                required: true,
                placeholder: "Enter full name",
                maxLength: 100,
              })}
              <label>
                Gender
                <select
                  value={data.gender || ""}
                  onChange={(e) => set("gender", e.target.value)}
                >
                  <option value="">Select gender</option>
                  {["Female", "Male", "Other", "Prefer not to say"].map((x) => (
                    <option key={x}>{x}</option>
                  ))}
                </select>
              </label>
              {field("email", "Email address", {
                type: "email",
                placeholder: "name@example.com",
              })}
              {field("mobile", "Mobile number", {
                type: "tel",
                placeholder: "+91",
                maxLength: 20,
              })}
              {data.person_type === 'student' && field('parent_mobile', 'Parent mobile number', {type:'tel',maxLength:20})}
              {data.person_type === 'student' && field('mother_mobile', 'Mother mobile number', {type:'tel',maxLength:20})}
            </div>
          </section>
          <section className="panel form-panel">
            <Section
              number="02"
              title={
                data.person_type === "student"
                  ? "Academic details"
                  : "Employment details"
              }
              text="Connect this profile to the right department and records."
            />
            <div className="form-grid">
              {data.person_type === "student" && field("registration_number", "Registration number", {
                required: true,
                placeholder: "23B81A4626",
                maxLength: 80,
              })}
              {data.person_type !== 'student' && field(
                "roll_number",
                "Employee ID",
                {
                  required: true,
                  placeholder:
                    data.person_type === "student"
                      ? "23B81A4626"
                      : "Enter employee ID",
                  maxLength: 80,
                },
              )}
              <label>Department <em>*</em><select required value={data.department || ""} onChange={(e) => set("department", e.target.value)}>
                <option value="">Select department</option>
                {[...new Set([...departments, ...overview.departments.map((d) => d.department), data.department].filter(Boolean))].map((name) => <option key={name} value={name}>{name}</option>)}
              </select></label>
              {data.person_type !== "student" && <>
                <label>Designation / role <em>*</em><select required value={otherDesignation ? '__other' : data.designation || ''} onChange={e => { setOtherDesignation(e.target.value === '__other'); set('designation', e.target.value === '__other' ? '' : e.target.value); }}>
                  <option value="">Select designation</option>{designations.map(role => <option key={role}>{role}</option>)}<option value="__other">Other</option>
                </select></label>
                {otherDesignation && field('designation','Enter designation / role',{required:true,maxLength:100})}
              </>}
              {field("joining_date", "Joining date", { type: "date" })}
              {field("unique_id", "Unique ID", { required: true, placeholder: "2023ENG111110026", maxLength: 36 })}
            </div>
          </section>
          {data.person_type === "student" && <section className="panel form-panel">
            <Section
              number="03"
              title="Residence type"
              text="Choose the student's residence."
            />
            <label className="standalone-label">Residence type</label>
            <div className="residence-options">
              {Object.entries(residenceNames).map(([value, label]) => (
                <button
                  type="button"
                  key={value}
                  onClick={() => set("residence", value)}
                  className={
                    data.residence === value
                      ? "residence selected"
                      : "residence"
                  }
                >
                  <House size={18} />
                  {label}
                  {data.residence === value && <Check size={15} />}
                </button>
              ))}
            </div>
            {['boys_hostel','girls_hostel'].includes(data.residence) && <div className="form-grid" style={{marginTop:16}}>
              {field('room_number', 'Hostel room number', {required:true,maxLength:30,placeholder:'e.g. B-204'})}
            </div>}
          </section>}
          <section className="panel form-panel">
            <Section number={data.person_type === "student" ? "04" : "03"} title="Biometric identity" text="Students use their registration number as the physical device User ID. SIMS remains the website identity." />
            {editing && data.person_type === 'student' && <DeviceIdentity user={editing} />}
            <div className="form-grid">
              <label>SIMS website ID<input disabled value={data.sims_id || "Generated on registration"} /></label>
              <label>{data.person_type === 'student' ? 'Student ID (registration number)' : 'Employee ID'}<input disabled value={(data.person_type === 'student' ? data.registration_number : data.roll_number) || 'Enter above'} /></label>
              <label>
                Fingerprint enrollment device
                <select
                  value={data.device_sn || ""}
                  onChange={(e) => set("device_sn", e.target.value)}
                >
                  <option value="">Save profile without device sync</option>
                  {overview.devices.map((d) => (
                    <option key={d.serial} value={d.serial}>
                      {deviceLabel(d)}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Profile status
                <select
                  value={data.active ? "active" : "inactive"}
                  onChange={(e) => set("active", e.target.value === "active")}
                >
                  <option value="active">Active</option>
                  <option value="inactive">Inactive</option>
                </select>
              </label>
            </div>
            <fieldset className="sync-device-options">
              <legend>Install fingerprints on selected devices</legend>
              <p>After enrollment, saved fingerprints are delivered automatically to these destinations when they connect and template delivery is enabled. Select a newly added machine here to send this user's existing templates.</p>
              {overview.devices.filter(d => d.serial !== data.device_sn).map(d => (
                <label key={d.serial}>
                  <input type="checkbox" checked={(data.sync_devices || []).includes(d.serial)}
                    onChange={e => set("sync_devices", e.target.checked
                      ? [...new Set([...(data.sync_devices || []), d.serial])]
                      : (data.sync_devices || []).filter(serial => serial !== d.serial))} />
                  <span>{deviceLabel(d)}</span>
                </label>
              ))}
              {overview.devices.filter(d => d.serial !== data.device_sn).length === 0 && <p>Add another device to select a delivery destination.</p>}
              <p>The enrollment device keeps the captured fingerprint. Unchecking a destination stops future delivery; it does not remove fingerprints already installed.</p>
            </fieldset>
            <div className="field-note">
              <Fingerprint size={17} />
              <span>
                The device user ID is sent to the enrollment device and selected destinations. New student IDs require a device that accepts letters and numbers.
              </span>
            </div>
            {!data.active && (
              <p className="warning-text">
                Inactive status applies to the campus profile. Device access
                must be disabled on the physical machine.
              </p>
            )}
          </section>
          {error && (
            <div className="error" role="alert">
              <AlertCircle size={18} />
              {error}
            </div>
          )}
          <div className="form-actions">
            <span>
              <ShieldCheck size={15} /> Admin-managed registration
            </span>
            <button type="button" className="secondary" onClick={onCancel}>
              Cancel
            </button>
            <button className="primary" disabled={busy}>
              <UserPlus size={17} />
              {busy ? "Saving…" : editing ? "Save changes" : "Register user"}
            </button>
          </div>
        </form>
        <aside className="registration-aside">
          <section className="identity-card">
            <div className="identity-heading">
              <span>PROFILE PREVIEW</span>
              <Fingerprint size={22} />
            </div>
            <div className="preview-person">
              {data.photo ? (
                <img src={data.photo} alt="Profile" />
              ) : (
                <div className="preview-avatar">
                  <GraduationCap size={32} />
                </div>
              )}
              <h3>{data.name || "Your new campus member"}</h3>
              <p>{(data.person_type === 'student' ? data.registration_number : data.roll_number) || "Registration number / Employee ID"}</p>
              <span className="preview-type">
                {typeNames[data.person_type]}
              </span>
            </div>
            <div className="preview-details">
              <div>
                <span>Department</span>
                <b>{data.department || "Not assigned"}</b>
              </div>
              <div>
                <span>{data.person_type === "student" ? "Residence" : "Role"}</span>
                <b>{data.person_type === "student" ? residenceNames[data.residence] : data.designation || "Not assigned"}</b>
              </div>
              <div>
                <span>SIMS ID</span>
                <b>{data.sims_id || "Assigned on save"}</b>
              </div>
              <div>
                <span>Status</span>
                <b className="preview-status">
                  <i />
                  {data.active ? "Active" : "Inactive"}
                </b>
              </div>
            </div>
            <div className="identity-footer">
              <ShieldCheck size={14} />
              Campus identity record
            </div>
          </section>
          <section className="panel completion">
            <div>
              <b>Profile essentials</b>
              <span>{completed}/{requiredFields.length}</span>
            </div>
            <div className="progress-track">
              <div style={{ width: (completed / requiredFields.length) * 100 + "%" }} />
            </div>
            <p>Complete the required fields to register this user.</p>
          </section>
          <section className="next-steps">
            <h4>WHAT HAPPENS NEXT?</h4>
            <div>
              <span>1</span>
              <p>
                <b>Save the profile</b>Details are stored in your campus
                directory.
              </p>
            </div>
            <div>
              <span>2</span>
              <p>
                <b>Sync with the device</b>Select a device to send the device User ID and name.
              </p>
            </div>
            <div>
              <span>3</span>
              <p>
                <b>Enroll their fingerprint</b>Click Enroll fingerprint in the
                directory, then ask the person to place their finger on the
                sensor.
              </p>
            </div>
          </section>
          <p className="aside-note">
            <ShieldCheck size={16} />Students use their registration number on devices. The SIMS website ID is generated on save.
          </p>
        </aside>
      </div>
    </>
  );
}
function Section({ number, title, text }) {
  return (
    <div className="section-heading">
      <span>{number}</span>
      <div>
        <h3>{title}</h3>
        <p>{text}</p>
      </div>
    </div>
  );
}
function DeleteProfile({ user, onClose, onDeleted }) {
  const dialog = useRef(null);
  const [deleted, setDeleted] = useState(Boolean(user.deleted_at));
  const [status, setStatus] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const endpoint = '/users/' + encodeURIComponent(user.user_id);
  useEffect(() => { dialog.current.showModal(); }, []);
  useEffect(() => {
    if (!deleted) return;
    let cancelled = false, timer;
    async function load() {
      try {
        const result = await api(endpoint + '/deletion');
        if (!cancelled) { setStatus(result); setError(''); }
      } catch (e) { if (!cancelled) setError(e.message); }
      if (!cancelled) timer = setTimeout(load, 5000);
    }
    load();
    return () => { cancelled = true; clearTimeout(timer); };
  }, [deleted, endpoint]);
  async function remove() {
    setBusy(true); setError('');
    try {
      setStatus(await api(endpoint, { method: 'DELETE' }));
      setDeleted(true); onDeleted();
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }
  async function retry() {
    setBusy(true); setError('');
    try { setStatus(await api(endpoint + '/deletion/retry', { method: 'POST' })); }
    catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }
  return <dialog ref={dialog} className="deletion-dialog" aria-labelledby="deletion-title" onCancel={onClose}>
    <h2 id="deletion-title">{deleted ? 'Device removal status' : 'Delete this user?'}</h2>
    <p><strong>{user.name}</strong> · {user.registration_number || user.roll_number || user.user_id}</p>
    {!deleted ? <>
      <p>This removes the profile from the active directory and erases its saved server fingerprint templates. Removal commands will be sent to every device known to have this user, including former destinations.</p>
      <p>Attendance history and the linked student record are retained. This cannot be undone here.</p>
      <p className="warning-text">Offline devices can still recognize this user until they reconnect and confirm removal.</p>
    </> : <>
      <p role="status">{!status ? 'Checking device removal…' : status.complete
        ? status.devices.length ? 'All listed devices acknowledged removal.' : 'Profile deleted. No associated devices were found.'
        : 'Profile deleted from the active directory. Device removal is still in progress.'}</p>
      <p>Pending means waiting for a device; sent means awaiting its acknowledgement. Check this status later under Deleted profiles.</p>
      <ul className="removal-devices">{status?.devices.map(d => <li key={d.id}>
        <strong>{deviceLabel(d)}</strong>
        <span className={'badge ' + (d.state === 'confirmed' ? 'green' : d.state === 'failed' ? 'red' : 'neutral')}>
          {({confirmed:'Removal acknowledged',sent:'Awaiting acknowledgement',pending:'Waiting for device',failed:'Removal failed'})[d.state] || d.state}
        </span>
        {d.state !== 'confirmed' && <small>{d.poll_age == null || d.poll_age > 120 ? 'No recent connection. Removal will wait for this device.' : 'Device is connected.'}</small>}
        {d.state === 'failed' && <small>Device returned: {d.result}</small>}
      </li>)}</ul>
      <p className="warning-text">Until removal is acknowledged, the device may still accept the fingerprint. After acknowledgement, test the device to verify access was removed.</p>
    </>}
    {error && <p className="error" role="alert">{error}</p>}
    <div className="form-actions">
      <button className="secondary" onClick={onClose} disabled={busy}>{deleted ? 'Close' : 'Cancel'}</button>
      {!deleted && <button className="danger-button" disabled={busy} onClick={remove}>{busy ? 'Deleting…' : 'Delete user and device fingerprints'}</button>}
      {deleted && status?.devices.some(d => d.state === 'failed') && <button className="primary" disabled={busy} onClick={retry}>Retry failed removals</button>}
    </div>
  </dialog>;
}

function Directory({ overview, onEdit, onNew, revision, initialDepartment = '' }) {
  const [deleting, setDeleting] = useState(null);
  const [refresh, setRefresh] = useState(0);
  const [enrolling, setEnrolling] = useState(null);
  const [filters, setFilters] = useState({
      q: readRoute().params.get('q') || "",
      department: initialDepartment,
      residence: readRoute().params.get('residence') || "",
      person_type: readRoute().params.get('person_type') || "",
      active: readRoute().params.get('active') || "",
      deleted: readRoute().params.get('deleted') || "false",
    }),
    [page, setPage] = useState(() => Math.max(1, Number(readRoute().params.get('page')) || 1)),
    [result, setResult] = useState({ items: [], total: 0 }),
    [error, setError] = useState(""),
    [loading, setLoading] = useState(true);
  useEffect(() => {
    history.replaceState(null, '', routeUrl('users', {...filters, page}));
  }, [filters, page]);
  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    let t;
    const load = () => {
      api("/users?" + new URLSearchParams({ ...filters, page }))
        .then((r) => {
          if (!cancelled) {
            setResult(r);
            if (
              r.items.some((row) =>
                ["pending", "sent"].includes(row.sync_state),
              )
            )
              t = setTimeout(load, 5000);
            setError("");
          }
        })
        .catch((e) => {
          if (!cancelled) setError(e.message);
        })
        .finally(() => {
          if (!cancelled) setLoading(false);
        });
    };
    t = setTimeout(load, 200);
    return () => {
      cancelled = true;
      clearTimeout(t);
    };
  }, [filters, page, revision, refresh]);
  function change(k, v) {
    setFilters((f) => ({ ...f, [k]: v }));
    setPage(1);
  }
  return (
    <>
      <PageTitle
        eyebrow="PEOPLE & PROFILES"
        title="Your campus directory"
        subtitle="Find the right person. Keep every identity connected."
      >
        <button className="primary" onClick={onNew}>
          <Plus size={17} />
          Register user
        </button>
      </PageTitle>
      <Stats stats={overview.stats} />
      <section className="panel directory">
        <div className="directory-heading">
          <h3>
            {filters.deleted === 'true' ? 'Deleted profiles' : 'All users'} <span className="count">{result.total}</span>
          </h3>
          <span>Students & staff</span>
        </div>
        <div className="filters">
          <select aria-label="Profile directory" value={filters.deleted} onChange={e => { change('deleted', e.target.value); change('active', ''); }}>
            <option value="false">Current profiles</option>
            <option value="true">Deleted profiles</option>
          </select>
          <div className="search-input">
            <Search size={17} />
            <input
              aria-label="Search users"
              placeholder="Search name, registration number or employee ID…"
              value={filters.q}
              onChange={(e) => change("q", e.target.value)}
            />
          </div>
          <select
            aria-label="Filter by department"
            value={filters.department}
            onChange={(e) => change("department", e.target.value)}
          >
            <option value="">All departments</option>
            {overview.departments.map((d) => (
              <option key={d.department}>{d.department}</option>
            ))}
          </select>
          <select
            aria-label="Filter by residence"
            value={filters.residence}
            onChange={(e) => change("residence", e.target.value)}
          >
            <option value="">All residences</option>
            {Object.entries(residenceNames).map(([k, v]) => (
              <option value={k} key={k}>
                {v}
              </option>
            ))}
          </select>
          <select
            aria-label="Filter by user type"
            value={filters.person_type}
            onChange={(e) => change("person_type", e.target.value)}
          >
            <option value="">All types</option>
            {Object.entries(typeNames).map(([k, v]) => (
              <option value={k} key={k}>
                {v}
              </option>
            ))}
          </select>
          <select
            aria-label="Filter by status"
            value={filters.active}
            onChange={(e) => change("active", e.target.value)}
          >
            <option value="">All statuses</option>
            <option value="1">Active</option>
            <option value="0">Inactive</option>
          </select>
        </div>
        {error && <div className="error">{error}</div>}
        {loading ? (
          <div className="table-loading">Loading profiles…</div>
        ) : result.items.length ? (
          <>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Name / Registration / Employee ID</th>
                    <th>Department</th>
                    <th>Residence / role</th>
                    <th>SIMS ID</th>
                    <th>Status</th>
                    <th>Device sync</th>
                    <th>Fingerprint</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {result.items.map((r) => (
                    <tr key={r.id}>
                      <td>
                        <div className="person-cell">
                          <span className="avatar">
                            {(r.name || "?").slice(0, 2).toUpperCase()}
                          </span>
                          <div>
                            <b>{r.name || "Incomplete profile"}</b>
                            <small>
                              {(r.person_type === 'student' ? r.registration_number : r.roll_number) || "ID needed"} ·{" "}
                              {typeNames[r.person_type]}
                            </small>
                          </div>
                        </div>
                      </td>
                      <td>{r.department || "Unassigned"}</td>
                      <td>{r.person_type === "student" ? residenceNames[r.residence] : (r.designation || typeNames[r.person_type])}</td>
                      <td className="mono"><b>{r.sims_id || "—"}</b></td>
                      <td>
                        <span
                          className={
                            "badge " + (r.active ? "green" : "neutral")
                          }
                        >
                          {r.deleted_at ? "Deleted" : r.active ? "Active" : "Inactive"}
                        </span>
                      </td>
                      <td>
                        <span
                          className={
                            "badge " +
                            (r.sync_state === "confirmed"
                              ? "green"
                              : r.sync_state === "failed"
                                ? "red"
                                : "neutral")
                          }
                        >
                          {r.deleted_at ? "Delivery stopped" : r.sync_state || "Not requested"}
                        </span>
                      </td>
                      <td>
                        {!r.deleted_at && <button
                          className="text-button"
                          onClick={() => setEnrolling(r)}
                        >
                          <Fingerprint size={15} />
                          Enroll fingerprint
                        </button>}
                      </td>
                      <td>
                        {!r.deleted_at && <button
                          className="text-button"
                          onClick={() => onEdit(r.user_id)}
                        >
                          Edit <ChevronRight size={14} />
                        </button>}
                        <button className="text-button delete-action" onClick={() => setDeleting(r)}>
                          {r.deleted_at ? 'Removal status' : 'Delete'}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="pagination">
              <span>
                Showing {(page - 1) * 20 + 1}–
                {Math.min(page * 20, result.total)} of {result.total} users
              </span>
              <button
                disabled={page === 1}
                onClick={() => setPage((p) => p - 1)}
              >
                Previous
              </button>
              <button
                disabled={page * 20 >= result.total}
                onClick={() => setPage((p) => p + 1)}
              >
                Next
              </button>
            </div>
          </>
        ) : (
          <Empty
            icon={Users}
            title={
              Object.entries(filters).some(([k,v]) => k !== 'deleted' && Boolean(v)) || filters.deleted === 'true'
                ? "No matching profiles"
                : "Your campus directory starts here"
            }
            text={
              Object.entries(filters).some(([k,v]) => k !== 'deleted' && Boolean(v)) || filters.deleted === 'true'
                ? "Try another search or clear the filters."
                : "Register your first student to connect their identity and attendance."
            }
            action={onNew}
            actionText="Register a user"
          />
        )}
      </section>
      {enrolling && (
        <EnrollmentDialog user={enrolling} devices={overview.devices} onClose={() => setEnrolling(null)} />
      )}
      {deleting && <DeleteProfile user={deleting} onClose={() => setDeleting(null)} onDeleted={() => { setRefresh(v => v + 1); setPage(1); }} />}
    </>
  );
}
function Reports({ overview }) {
  const [reportType, setReportType] = useState("presence");
  const [filters, setFilters] = useState({
      start: today(),
      end: today(),
      department: "",
      residence: "",
      user_id: "",
    }),
    [result, setResult] = useState(null),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [exporting, setExporting] = useState(false),
    [period, setPeriod] = useState("daily");
  const change = (k, v) => {
    setFilters((f) => ({ ...f, [k]: v }));
    setResult(null);
  };
  async function load() {
    setBusy(true);
    setError("");
    try {
      setResult(await api("/" + reportType + "?" + new URLSearchParams(filters)));
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  async function download(format) {
    setExporting(true);
    setError("");
    try {
      const r = await fetch(
        "/api/" + reportType + "?" + new URLSearchParams({ ...filters, format }),
      );
      if (!r.ok) {
        const d = await r.json();
        throw new Error(d.detail || "Export failed");
      }
      const url = URL.createObjectURL(await r.blob());
      const a = document.createElement("a");
      a.href = url;
      a.download = reportType + "-" + filters.start + "." + format;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) {
      setError(e.message);
    } finally {
      setExporting(false);
    }
  }
  return (
    <>
      <PageTitle
        eyebrow="ATTENDANCE & HISTORY"
        title="Every punch, in one place."
        subtitle="View daily and monthly records by department, residence or individual."
      />
      <div className="report-shortcuts" aria-label="Report shortcuts">
        {[['daily','Daily attendance','Check-in, check-out and outside time',CalendarDays],['monthly','Monthly attendance','Review a complete month',ClipboardList],['punches','Transaction log','Each punch and its source device',Fingerprint]].map(([key,label,description,I]) => <button key={key} className={'report-shortcut ' + ((key === 'punches' ? reportType === 'attendance' : reportType === 'presence' && period === key) ? 'selected' : '')} onClick={() => {
          setResult(null); setReportType(key === 'punches' ? 'attendance' : 'presence');
          if (key === 'daily') { setPeriod('daily'); setFilters(f => ({...f,start:today(),end:today()})); }
          if (key === 'monthly') { const d=new Date(); setPeriod('monthly'); setFilters(f => ({...f,start:new Date(d.getFullYear(),d.getMonth(),1).toLocaleDateString('en-CA'),end:new Date(d.getFullYear(),d.getMonth()+1,0).toLocaleDateString('en-CA')})); }
        }}><I size={24}/><strong>{label}</strong><span>{description}</span></button>)}
      </div>
      <div className="info subtle">
        <CalendarDays size={20} />
        <div>
          <b>Attendance events are ready to review</b>
          <p>
            Late arrivals and absences will be calculated after college and
            hostel timing rules are configured. Event names use the standard
            device status codes and should be verified on your machine.
          </p>
        </div>
      </div>
      <section className="panel reports-filter">
        <div className="tabs">
          <button className={reportType === "presence" ? "selected" : ""} onClick={() => {setReportType("presence"); setResult(null);}}>Daily summary</button>
          <button className={reportType === "attendance" ? "selected" : ""} onClick={() => {setReportType("attendance"); setResult(null);}}>Individual punches</button>
        </div>
        <div className="tabs">
          {["daily", "monthly", "custom"].map((p) => (
            <button
              className={period === p ? "selected" : ""}
              key={p}
              onClick={() => {
                setPeriod(p);
                setResult(null);
                if (p === "daily")
                  setFilters((f) => ({ ...f, start: today(), end: today() }));
                if (p === "monthly") {
                  const d = new Date();
                  setFilters((f) => ({
                    ...f,
                    start: new Date(
                      d.getFullYear(),
                      d.getMonth(),
                      1,
                    ).toLocaleDateString("en-CA"),
                    end: new Date(
                      d.getFullYear(),
                      d.getMonth() + 1,
                      0,
                    ).toLocaleDateString("en-CA"),
                  }));
                }
              }}
            >
              {p[0].toUpperCase() + p.slice(1)}
            </button>
          ))}
        </div>
        <div className="report-fields">
          <label>
            From
            <input
              type="date"
              value={filters.start}
              onChange={(e) => change("start", e.target.value)}
            />
          </label>
          <label>
            To
            <input
              type="date"
              value={filters.end}
              onChange={(e) => change("end", e.target.value)}
            />
          </label>
          <label>
            Department
            <select
              value={filters.department}
              onChange={(e) => change("department", e.target.value)}
            >
              <option value="">All departments</option>
              {overview.departments.map((d) => (
                <option key={d.department}>{d.department}</option>
              ))}
            </select>
          </label>
          <label>
            Residence
            <select
              value={filters.residence}
              onChange={(e) => change("residence", e.target.value)}
            >
              <option value="">All residences</option>
              {Object.entries(residenceNames).map(([k, v]) => (
                <option value={k} key={k}>
                  {v}
                </option>
              ))}
            </select>
          </label>
          <label>
            Biometric ID
            <input
              placeholder="All users"
              value={filters.user_id}
              onChange={(e) => change("user_id", e.target.value)}
            />
          </label>
        </div>
        <button className="primary" disabled={busy} onClick={load}>
          <Search size={16} />
          {busy ? "Loading…" : "View attendance"}
        </button>
      </section>
      {error && (
        <div className="error" role="alert">
          {error}
        </div>
      )}
      {result && (
        <section className="panel directory">
          <div className="directory-heading">
            <div>
              <h3>
                {reportType === "presence" ? "Daily attendance" : "Attendance records"} <span className="count">{result.total}</span>
              </h3>
              <p>
                {filters.start} to {filters.end}
              </p>
            </div>
            <div className="export-actions">
              <button
                disabled={exporting}
                className="secondary"
                onClick={() => download("csv")}
              >
                <Download size={16} />
                CSV
              </button>
              <button
                disabled={exporting}
                className="secondary"
                onClick={() => download("xlsx")}
              >
                <Download size={16} />
                Excel
              </button>
              <button className="secondary" onClick={() => window.print()}>
                Print / PDF
              </button>
            </div>
          </div>
          {result.total > 1000 && (
            <p className="warning-text">
              Showing the latest 1,000 punches. Download CSV or Excel for the
              full selected range. Print includes the visible rows.
            </p>
          )}
          {result.items.length ? (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>User</th>
                    <th>Registration / Employee ID</th>
                    <th>Department</th>
                    {reportType === "presence" ? <><th>Date</th><th>Check-in</th><th>Check-out</th><th>Outside time</th></> : <><th>Date & time</th><th>Event / code</th><th>Device</th></>}
                  </tr>
                </thead>
                <tbody>
                  {result.items.map((r, i) => (
                    <tr key={i}>
                      <td>
                        <b>{r.name}</b>
                        <small>
                          {r.roll_number || "No linked registration / employee ID"}
                        </small>
                      </td>
                      <td className="mono">{r.roll_number || r.user_id}</td>
                      <td>{r.department || "Unassigned"}</td>
                      {reportType === "presence" ? <>
                        <td>{r.date}</td>
                        <td>{r.check_in ? r.check_in.replace("T", " ") : "—"}</td>
                        <td>{r.check_out ? r.check_out.replace("T", " ") : "—"}</td>
                        <td>{r.outside_time}{r.unmatched_checkout ? " · awaiting return" : ""}</td>
                      </> : <>
                        <td>{r.punch_time.replace("T", " ")}</td>
                        <td><span className="badge neutral">{r.event} · {r.status}</span></td>
                        <td className="mono">{deviceLabel(overview.devices.find(d => d.serial === r.device_sn) || {device_sn:r.device_sn})}</td>
                      </>}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <Empty
              icon={ClipboardList}
              title="No punches in this period"
              text="Choose another date range or adjust the filters."
            />
          )}
          <p className="report-credit">Last report by sircrrcoestd.in · Developed by CSE-Cyber Security</p>
        </section>
      )}
    </>
  );
}

function PollingStatus({ device }) {
  const recent = device?.poll_age != null && device.poll_age <= 90;
  return (
    <div className="poll-info">
      <span className={"badge " + (recent ? "green" : "amber")}>
        {recent ? "Checking for commands" : "No recent command checks"}
      </span>
      <p>
        {device?.last_poll_at
          ? "Last check " + new Date(device.last_poll_at).toLocaleString()
          : "No command checks recorded by this receiver."}
      </p>
    </div>
  );
}

function EnrollmentDialog({ user, devices = [], onClose }) {
  const trackedRequest = useRef(null);
  const [resultPopup, setResultPopup] = useState(null);
  const [confirmReplace, setConfirmReplace] = useState(false);
  const [state, setState] = useState(null),
    [finger, setFinger] = useState(0),
    [busy, setBusy] = useState(false),
    [uploading, setUploading] = useState(false),
    [error, setError] = useState(""),
    [connectionError, setConnectionError] = useState("");
  const url = "/users/" + encodeURIComponent(user.user_id) + "/enrollment";
  useEffect(() => {
    if (busy) return;
    let live = true,
      timer;
    async function refresh() {
      try {
        const next = await api(url);
        if (live) {
          setState(next);
          setConnectionError("");
          const current = next.request;
          if (trackedRequest.current === null && current && ["pending", "sent", "awaiting_template"].includes(current.state)) trackedRequest.current = current.id;
          if (current?.id === trackedRequest.current && ["template_saved", "failed", "expired"].includes(current.state)) {
            setResultPopup(current);
            trackedRequest.current = -1;
          }
        }
      } catch (e) {
        if (live) setConnectionError(e.message);
      } finally {
        if (live) timer = setTimeout(refresh, 3000);
      }
    }
    refresh();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [url, busy]);
  const request = state?.request;
  const device = state?.device;
  const sync = state?.registration;
  const waiting = ["pending", "sent"].includes(request?.state);
  const assigned = device?.device_sn;
  const noPoll = device?.poll_age == null || device.poll_age > 90;
  const slotSaved = state?.templates?.some((t) => t.finger_id === finger);
  const templateSavedForSelection = request?.state === "template_saved" && request.finger_id === finger;
  const ready =
    user.active &&
    assigned &&
    assigned === user.device_sn &&
    ["confirmed", "pending", "sent"].includes(sync?.state);
  const syncLabel = {
    pending: "Profile queued for delivery",
    sent: "Waiting for profile confirmation",
    confirmed: "Profile confirmed by device",
    failed: "Profile rejected by device",
    superseded: "Profile sync cancelled",
  };
  const scanLabel = {
    pending:
      sync?.state === "confirmed"
        ? "Waiting for the next command check"
        : "Scan queued behind registration",
    sent: "Scan requested. Follow the prompt on the machine.",
    awaiting_template: "Device confirmed capture. Waiting for the template.",
    template_saved: "Encrypted fingerprint template saved",
    failed: "Enrollment failed",
    expired: "Scan request expired",
    superseded: "Scan request cancelled",
  };
  let detail;
  if (!user.active) detail = "Activate this profile to enroll a fingerprint.";
  else if (!assigned)
    detail = "Edit this profile, select a biometric device and save.";
  else if (assigned !== user.device_sn)
    detail = "This profile changed. Reopen it to check the device.";
  else if (!ready)
    detail =
      "Check the assigned device and save the profile again to retry registration.";
  else if (noPoll)
    detail =
      "The machine must contact the updated receiver at its configured server IP and port. Check the receiver service and the LAN connection before requesting a scan.";
  else if (sync.state === "pending")
    detail = "The profile will be sent on the next command check.";
  else if (sync.state === "sent")
    detail = "The server is waiting for the machine to accept this profile.";
  else
    detail =
      "Have the person ready at the scanner. Ask them to touch the sensor only when the machine prompts them.";
  async function enroll(replace = false) {
    if (slotSaved && !replace) { setConfirmReplace(true); return; }
    setConfirmReplace(false);
    setBusy(true);
    setError("");
    try {
      const queued = await api(url, {
        method: "POST",
        body: JSON.stringify({ finger_id: finger, replace }),
      });
      trackedRequest.current = queued.id;
      setState((prev) => ({ ...prev, request: queued }));
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  if (resultPopup) return (
    <div className="modal-backdrop">
      <section className="panel enrollment-outcome" role="alertdialog" aria-modal="true" aria-labelledby="enrollment-outcome-title">
        {resultPopup.state === "template_saved" ? <CheckCircle2 className="outcome-icon success" size={64} /> : <AlertCircle className="outcome-icon failure" size={64} />}
        <h2 id="enrollment-outcome-title">{resultPopup.state === "template_saved" ? "Enrollment successful!" : "Enrollment not completed"}</h2>
        <p>{user.name} · {fingerName(resultPopup.finger_id)}</p>
        <p>{resultPopup.state === "template_saved" ? "The fingerprint template is encrypted and saved in the server database." : resultPopup.message || "The device did not confirm completion before the request expired. Check the machine before trying again."}</p>
        <div className="form-actions"><button autoFocus className="primary" onClick={onClose}>Back to user directory</button><button className="secondary" onClick={() => setResultPopup(null)}>{resultPopup.state === "template_saved" ? "Manage more fingers" : "Review and retry"}</button></div>
      </section>
    </div>
  );
  async function requestUpload() {
    setUploading(true);
    setError("");
    try {
      await api(url + "/upload", {
        method: "POST",
        body: JSON.stringify({ finger_id: request?.finger_id ?? finger }),
      });
      setError("");
      setState((prev) => ({ ...prev }));
    } catch (e) {
      setError(e.message);
    } finally {
      setUploading(false);
    }
  }
  return (
    <div className="modal-backdrop">
      <section
        className="panel enrollment-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="enrollment-title"
      >
        <button
          className="icon-button modal-close"
          aria-label="Close enrollment"
          onClick={onClose}
        >
          <X />
        </button>
        <p className="eyebrow">FINGERPRINT ENROLLMENT</p>
        <h2 id="enrollment-title">{user.name}</h2>
        <p>
          {user.registration_number || user.roll_number || user.user_id} &middot;{" "}
          {deviceLabel(devices.find(d => d.serial === (assigned || user.device_sn)) || {device_sn:assigned || user.device_sn})}
        </p>
        {!state && !connectionError && (
          <p>Checking registration and device status...</p>
        )}
        {state && (
          <>
            <div className="delivery-status">
              {assigned && <PollingStatus device={device} />}
              <b>
                {syncLabel[sync?.state] || "Registration has not been sent"}
                {sync?.state === "failed" && " (code " + sync.result + ")"}
              </b>
              <p>{detail}</p>
            </div>
            {request && (
              <div className="enrollment-status" role="status">
                <b>{scanLabel[request.state] || request.state}</b>
                <p>
                  {fingerName(request.finger_id)} · Device finger {request.finger_id}
                  {waiting &&
                    request.expires_at &&
                    " / Expires at " +
                      new Date(request.expires_at).toLocaleTimeString()}
                </p>
                {request.message && <p>{request.message}</p>}
                {request.state === "expired" && (
                  <p>
                    {request.sent_at
                      ? "The machine did not acknowledge the scan."
                      : "The request expired before it could be sent."}
                  </p>
                )}
                {request.state === "template_saved" && (
                  <p>The template is already uploaded and encrypted on the VPS. No upload button is needed for this finger.</p>
                )}
                {(request.state === "awaiting_template" || request.state === "confirmed") && (
                  <button type="button" className="secondary upload-template-button" disabled={uploading || waiting} onClick={requestUpload}>
                    <Upload size={15} />
                    {uploading ? "Requesting template…" : "Request upload to VPS"}
                  </button>
                )}
              </div>
            )}
            {templateSavedForSelection && (
              <div className="enrollment-result success" role="status">
                <CheckCircle2 size={22} />
                <div><b>Fingerprint registration successful</b><span>Device capture confirmed and template saved on the VPS.</span></div>
              </div>
            )}
            {request && ["failed", "expired"].includes(request.state) && (
              <div className="enrollment-result failure" role="alert">
                <AlertCircle size={22} />
                <div><b>Fingerprint registration was not completed</b><span>{request.message || "The device did not complete the request. Check the connection and try again."}</span></div>
              </div>
            )}
            <div className="finger-picker">
              <div className="finger-picker-heading"><b>Select a finger</b><span>Each finger maps to one device slot.</span></div>
              <div className="finger-hands">
                {['left', 'right'].map((hand) => <FingerHandGraphic key={hand} hand={hand} selected={finger} saved={state.templates.filter((template) => template.finger_id !== null).map((template) => template.finger_id)} disabled={waiting || busy || confirmReplace} onSelect={setFinger} />)}
              </div>
              <p className="selected-finger">Selected: <b>{fingerName(finger)}</b> · Device finger {finger}</p>
              <p className="finger-legend">White: available · Green: saved · Pink: selected</p>
              <p className="finger-legend">Numbers match the machine screen. Older enrollments keep their original slot; verify the physical finger before replacing it.</p>
            </div>
            <p>
              {slotSaved
                ? "This slot is saved. Choose Replace fingerprint to capture it again."
                : "The scan waits for profile confirmation and expires after three minutes. Closing this window does not cancel it."}
            </p>
          </>
        )}
        {(connectionError || error) && (
          <div className="error" role="alert">
            {connectionError || error}
          </div>
        )}
        {confirmReplace && <div className="replacement-confirm" role="alert">
          <b>Replace {fingerName(finger)} (device finger {finger})?</b>
          <p>A new scan will replace this slot on the selected device. The server copy is updated when the new template arrives.</p>
          <button className="secondary" onClick={() => setConfirmReplace(false)}>Cancel</button>{" "}
          <button className="primary" onClick={() => enroll(true)}>Confirm replacement</button>
        </div>}
        <div className="form-actions">
          <button className="secondary" onClick={onClose}>
            Close
          </button>
          <button
            className="primary"
            disabled={busy || uploading || waiting || !ready || !!connectionError || confirmReplace}
            onClick={() => enroll(false)}
          >
            <Fingerprint size={17} />
            {busy
              ? "Requesting..."
              : waiting
                ? "Request active"
                : slotSaved ? "Replace fingerprint" : noPoll || sync?.state !== "confirmed"
                  ? "Queue enrollment"
                  : "Enroll fingerprint"}
          </button>
        </div>
      </section>
    </div>
  );
}
