import { useEffect, useState } from "react";
import { Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { setSessionExpiredHandler } from "./components/api.js";
import AdminDashboard from "./pages/AdminDashboard.jsx";
import Login from "./pages/Login.jsx";
import Register from "./pages/Register.jsx";
import Workspace from "./pages/Workspace.jsx";

export default function App() {
  const [session, setSession] = useState(null);
  const [activePreview, setActivePreview] = useState("sql");
  const location = useLocation();
  const navigate = useNavigate();
  const isWorkspace = location.pathname === "/workspace";
  const isAdminSection = location.pathname === "/admin";
  const previewRows = activePreview === "sql"
    ? [
        ["01", "SELECT id, name"],
        ["02", "FROM records"],
        ["03", "LIMIT 50;"],
      ]
    : [
        ["01", "SCOPE     ACCOUNT-ISOLATED"],
        ["02", "TABLES    USER-DEFINED"],
        ["03", "ACCESS    ROLE-BASED"],
      ];

  useEffect(() => {
    setSessionExpiredHandler(() => {
      setSession(null);
      navigate("/login", {
        replace: true,
        state: { sessionExpired: true },
      });
    });
    return () => setSessionExpiredHandler(null);
  }, [navigate]);

  function handleAuthPointerMove(event) {
    if (isWorkspace || event.pointerType !== "mouse") return;
    const bounds = event.currentTarget.getBoundingClientRect();
    const x = ((event.clientX - bounds.left) / bounds.width) * 100;
    const y = ((event.clientY - bounds.top) / bounds.height) * 100;
    event.currentTarget.style.setProperty("--pointer-x", `${x}%`);
    event.currentTarget.style.setProperty("--pointer-y", `${y}%`);
  }

  function clearAuthPointer(event) {
    event.currentTarget.style.removeProperty("--pointer-x");
    event.currentTarget.style.removeProperty("--pointer-y");
  }

  return (
    <main
      className={`app-shell${isWorkspace ? " workspace-shell" : ""}${isAdminSection ? " admin-shell" : ""}`}
    >
      <section className="brand-panel">
        <div className="brand-identity">
          <svg className="brand-mark" viewBox="0 0 48 48" aria-hidden="true">
            <ellipse cx="24" cy="12" rx="16" ry="7" fill="none" stroke="currentColor" strokeWidth="2.5" />
            <path d="M8 12v24c0 4 7.2 7 16 7s16-3 16-7V12" fill="none" stroke="currentColor" strokeWidth="2.5" />
            <path d="M8 24c0 4 7.2 7 16 7s16-3 16-7" fill="none" stroke="currentColor" strokeWidth="2.5" />
          </svg>
          <p className="eyebrow">SQL WORKSPACE</p>
        </div>
        <h1>Database Management Portal.</h1>
        <p className="brand-copy">
          Sign in to organize tables, run SQL commands, and monitor account activity.
        </p>
        <div className="brand-decoration" aria-label="Interactive workspace preview">
          <div className="brand-console-topline" role="group" aria-label="Preview mode">
            <button
              aria-pressed={activePreview === "database"}
              className="brand-preview-tab"
              onClick={() => setActivePreview("database")}
              type="button"
            >
              DATABASE
            </button>
            <svg
              aria-hidden="true"
              className="brand-network-graphic"
              fill="none"
              viewBox="0 0 100 40"
            >
              <g stroke="currentColor" strokeLinecap="round" strokeLinejoin="round">
                <path d="M24 17h15m22 0h15M50 12V6m0 22v-6" />
                <ellipse cx="16" cy="11" rx="8" ry="3" />
                <path d="M8 11v15c0 1.7 3.6 3 8 3s8-1.3 8-3V11m-16 7c0 1.7 3.6 3 8 3s8-1.3 8-3" />
                <ellipse cx="84" cy="11" rx="8" ry="3" />
                <path d="M76 11v15c0 1.7 3.6 3 8 3s8-1.3 8-3V11m-16 7c0 1.7 3.6 3 8 3s8-1.3 8-3" />
                <rect x="42" y="12" width="16" height="10" rx="3" />
              </g>
              <circle cx="50" cy="17" r="2" fill="currentColor" />
              <circle cx="50" cy="5" r="2" fill="#4ADE80" />
              <circle cx="50" cy="31" r="2" fill="#38BDF8" />
            </svg>
            <button
              aria-pressed={activePreview === "sql"}
              className="brand-preview-tab"
              onClick={() => setActivePreview("sql")}
              type="button"
            >
              SQL EDITOR
            </button>
          </div>
          <div
            aria-label={`${activePreview === "sql" ? "SQL editor" : "Database"} preview`}
            className="brand-console-code"
            key={activePreview}
            role="region"
          >
            {previewRows.map(([line, content]) => (
              <div className="brand-preview-row" key={line}>
                <span>{line}</span>
                <code>{content}</code>
              </div>
            ))}
          </div>
          <div className="brand-console-status">
            <span className="brand-security-badge">
              <svg
                aria-hidden="true"
                className="brand-security-icon"
                fill="none"
                viewBox="0 0 24 24"
              >
                <path d="M12 3.5 19 6.4v5.2c0 4.1-2.6 7.5-7 9.2-4.4-1.7-7-5.1-7-9.2V6.4l7-2.9Z" />
                <path d="m9 12 2 2 4-4.2" />
              </svg>
              <span className="brand-security-pulse" />
              <span className="brand-security-text">
                Role-Based Access &amp; Live Alerts
              </span>
            </span>
          </div>
        </div>
      </section>
      <section
        className="form-panel"
        onPointerLeave={!isWorkspace ? clearAuthPointer : undefined}
        onPointerMove={!isWorkspace ? handleAuthPointerMove : undefined}
      >
        <Routes>
          <Route
            path="/login"
            element={
              session ? (
                <Navigate
                  to={session.role === "admin" ? "/admin" : "/workspace"}
                  replace
                />
              ) : (
                <Login
                  onLogin={(loginResponse) => setSession(loginResponse)}
                />
              )
            }
          />
          <Route
            path="/register"
            element={
              session ? (
                <Navigate
                  to={session.role === "admin" ? "/admin" : "/workspace"}
                  replace
                />
              ) : (
                <Register />
              )
            }
          />
          <Route
            path="/workspace"
            element={
              session ? (
                <Workspace
                  accessToken={session.access_token}
                  user={session}
                  onLogout={() => setSession(null)}
                />
              ) : (
                <Navigate to="/login" replace />
              )
            }
          />
          <Route
            path="/admin"
            element={
              !session ? (
                <Navigate to="/login" replace />
              ) : session.role === "admin" ? (
                <AdminDashboard
                  accessToken={session.access_token}
                  user={session}
                  onLogout={() => setSession(null)}
                />
              ) : (
                <Navigate to="/workspace" replace />
              )
            }
          />
          <Route
            path="*"
            element={
              <Navigate
                to={
                  session
                    ? session.role === "admin" ? "/admin" : "/workspace"
                    : "/login"
                }
                replace
              />
            }
          />
        </Routes>
      </section>
    </main>
  );
}
