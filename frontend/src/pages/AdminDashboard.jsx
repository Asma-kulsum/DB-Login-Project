import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  getAuthorizedJson,
  postAuthorizedJson,
} from "../components/api.js";

function formatLastLogin(timestamp) {
  if (!timestamp) return "Never";

  const hasTimezone = /(?:Z|[+-]\d{2}:\d{2})$/i.test(timestamp);
  const date = new Date(hasTimezone ? timestamp : `${timestamp}Z`);
  return Number.isNaN(date.getTime()) ? timestamp : date.toLocaleString();
}

export default function AdminDashboard({ accessToken, user, onLogout }) {
  const [users, setUsers] = useState([]);
  const [filter, setFilter] = useState("logged-in");
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState("");
  const [updatingUserId, setUpdatingUserId] = useState(null);

  const loadUsers = useCallback(async () => {
    setIsLoading(true);
    setError("");
    try {
      const result = await getAuthorizedJson("/admin/users", accessToken);
      setUsers(result);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setIsLoading(false);
    }
  }, [accessToken]);

  useEffect(() => {
    loadUsers();
  }, [loadUsers]);

  async function changeUserRole(targetUser) {
    const nextRole = targetUser.role === "admin" ? "user" : "admin";
    setUpdatingUserId(targetUser.id);
    setError("");
    try {
      const updatedUser = await postAuthorizedJson(
        `/admin/users/${targetUser.id}/role`,
        accessToken,
        { role: nextRole },
      );
      setUsers((currentUsers) =>
        currentUsers.map((entry) =>
          entry.id === updatedUser.id ? updatedUser : entry,
        ),
      );
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setUpdatingUserId(null);
    }
  }

  const loggedInUsers = users.filter((entry) => entry.last_login_at !== null);
  const visibleUsers = filter === "logged-in" ? loggedInUsers : users;
  const activeAdmins = users.filter((entry) => entry.role === "admin").length;

  return (
    <div className="admin-dashboard">
      <header className="workspace-topbar admin-dashboard-topbar">
        <div className="workspace-brand">
          <span className="admin-dashboard-mark" aria-hidden="true">A</span>
          <span>Admin Section</span>
        </div>
        <div className="workspace-account">
          <span className="workspace-account-email">{user.email}</span>
          <span className="role-badge role-badge-admin">ADMIN</span>
          <Link className="section-switch-link" to="/workspace">
            SQL Workspace
          </Link>
          <button className="header-signout" onClick={onLogout} type="button">
            Sign out
          </button>
        </div>
      </header>

      <section
        aria-label="Login confirmation"
        aria-live="polite"
        className="notification-banner login-success-banner"
        role="status"
      >
        <strong>{user.loginNotificationMessage || "Login successful"}</strong>
        <p>
          Welcome back, {user.email}. You are signed in as an administrator.
          {user.emailNotificationDetail && (
            <small>{user.emailNotificationDetail}</small>
          )}
        </p>
      </section>

      <main className="admin-dashboard-content">
        <section className="admin-dashboard-heading">
          <div>
            <p className="eyebrow">ACCOUNT MANAGEMENT</p>
            <h1>Login activity</h1>
            <p>Review account access and manage user roles.</p>
          </div>
          <button
            className="secondary-button"
            disabled={isLoading}
            onClick={loadUsers}
            type="button"
          >
            {isLoading ? "Refreshing..." : "Refresh"}
          </button>
        </section>

        <section className="admin-summary-cards" aria-label="Account summary">
          <article className="admin-summary-card">
            <span>Total Registered Users</span>
            <strong>{users.length}</strong>
          </article>
          <article className="admin-summary-card">
            <span>Logged-In Users</span>
            <strong>{loggedInUsers.length}</strong>
          </article>
          <article className="admin-summary-card">
            <span>Active Admins</span>
            <strong>{activeAdmins}</strong>
          </article>
        </section>

        <section className="admin-accounts-panel" aria-label="Registered accounts">
          <div className="admin-accounts-toolbar">
            <div>
              <h2>Accounts</h2>
              <p>Filter the list by login activity.</p>
            </div>
            <div className="admin-filter-toggle" role="group" aria-label="Account filter">
              <button
                aria-pressed={filter === "logged-in"}
                className={filter === "logged-in" ? "active" : ""}
                onClick={() => setFilter("logged-in")}
                type="button"
              >
                Logged-in Users
              </button>
              <button
                aria-pressed={filter === "all"}
                className={filter === "all" ? "active" : ""}
                onClick={() => setFilter("all")}
                type="button"
              >
                All Registered Users
              </button>
            </div>
          </div>

          {error && <p className="admin-panel-error" role="alert">{error}</p>}
          {isLoading && users.length === 0 ? (
            <p className="admin-empty-state">Loading accounts...</p>
          ) : visibleUsers.length ? (
            <div className="admin-users-table-wrap">
              <table className="admin-users-table">
                <thead>
                  <tr>
                    <th scope="col">User ID</th>
                    <th scope="col">Email</th>
                    <th scope="col">Mobile</th>
                    <th scope="col">Role</th>
                    <th scope="col">Total Logins</th>
                    <th scope="col">Last Login</th>
                    <th scope="col">Action</th>
                  </tr>
                </thead>
                <tbody>
                  {visibleUsers.map((entry) => {
                    const isOwnAccount = entry.id === user.id;
                    const isUpdating = updatingUserId === entry.id;
                    return (
                      <tr key={entry.id}>
                        <td>{entry.id}</td>
                        <td>{entry.email}</td>
                        <td>{entry.mobile}</td>
                        <td>
                          <span className={`admin-user-role ${entry.role}`}>
                            {entry.role}
                          </span>
                        </td>
                        <td>{entry.login_count}</td>
                        <td>{formatLastLogin(entry.last_login_at)}</td>
                        <td>
                          <button
                            className="role-action-button"
                            disabled={isOwnAccount || isUpdating}
                            onClick={() => changeUserRole(entry)}
                            title={isOwnAccount ? "You cannot change your own role." : undefined}
                            type="button"
                          >
                            {isUpdating
                              ? "Saving..."
                              : entry.role === "admin" ? "Demote" : "Promote"}
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          ) : !error ? (
            <p className="admin-empty-state">
              {filter === "logged-in"
                ? "No accounts have logged in yet."
                : "No registered accounts."}
            </p>
          ) : null}
        </section>
      </main>
    </div>
  );
}
