import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  getAuthorizedJson,
  postAuthorizedJson,
} from "../components/api.js";

const starterQuery = `CREATE TABLE notes (
  id INTEGER PRIMARY KEY,
  title TEXT NOT NULL,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);`;

const newTableQuery = `CREATE TABLE new_table (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL
);`;

const snippets = [
  { label: "Select rows", sql: "SELECT * FROM notes LIMIT 50;" },
  { label: "Insert row", sql: "INSERT INTO notes (title) VALUES ('New note');" },
  { label: "Create table", sql: newTableQuery },
];

function formatCell(value) {
  if (value === null) return "NULL";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

function DatabaseIcon({ className = "" }) {
  return (
    <svg
      aria-hidden="true"
      className={className}
      fill="none"
      viewBox="0 0 24 24"
    >
      <ellipse cx="12" cy="5" rx="8" ry="3" />
      <path d="M4 5v14c0 1.66 3.58 3 8 3s8-1.34 8-3V5" />
      <path d="M4 12c0 1.66 3.58 3 8 3s8-1.34 8-3" />
    </svg>
  );
}

function TableIcon() {
  return (
    <svg aria-hidden="true" className="table-icon" fill="none" viewBox="0 0 18 18">
      <rect x="2.25" y="2.25" width="13.5" height="13.5" rx="2" />
      <path d="M2.5 6.5h13M6.5 6.75v8.5" />
    </svg>
  );
}

export default function Workspace({ accessToken, user, onLogout }) {
  const [sql, setSql] = useState(starterQuery);
  const [isEditorMaximized, setIsEditorMaximized] = useState(false);
  const [tables, setTables] = useState([]);
  const [selectedTable, setSelectedTable] = useState("");
  const [queryResult, setQueryResult] = useState(null);
  const [executionTimeMs, setExecutionTimeMs] = useState(null);
  const [error, setError] = useState("");
  const [loadingTables, setLoadingTables] = useState(true);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const editorRef = useRef(null);
  const lineNumbersRef = useRef(null);

  const refreshTables = useCallback(async () => {
    setLoadingTables(true);
    try {
      const result = await getAuthorizedJson("/workspace/tables", accessToken);
      setTables(result.tables);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setLoadingTables(false);
    }
  }, [accessToken]);

  useEffect(() => {
    refreshTables();
  }, [refreshTables]);

  async function executeQuery() {
    if (isSubmitting) return;
    setError("");
    setQueryResult(null);
    setExecutionTimeMs(null);
    setIsSubmitting(true);
    const startedAt = performance.now();
    try {
      const result = await postAuthorizedJson("/workspace/query", accessToken, {
        sql,
      });
      setQueryResult(result);
      setExecutionTimeMs(performance.now() - startedAt);
      await refreshTables();
    } catch (requestError) {
      setExecutionTimeMs(performance.now() - startedAt);
      setError(requestError.message);
    } finally {
      setIsSubmitting(false);
    }
  }

  function runQuery(event) {
    event.preventDefault();
    executeQuery();
  }

  function selectTable(tableName) {
    const escapedName = tableName.replaceAll('"', '""');
    setSelectedTable(tableName);
    setSql(`SELECT * FROM "${escapedName}" LIMIT 200;`);
    setQueryResult(null);
    setExecutionTimeMs(null);
    setError("");
    editorRef.current?.focus();
  }

  function handleEditorKeyDown(event) {
    if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
      event.preventDefault();
      executeQuery();
    }
  }

  function syncLineNumbers(event) {
    if (lineNumbersRef.current) {
      lineNumbersRef.current.scrollTop = event.currentTarget.scrollTop;
    }
  }

  return (
    <div className="workspace-studio">
      <header className="workspace-topbar">
        <div className="workspace-brand">
          <DatabaseIcon className="workspace-brand-mark" />
          <span>SQL Workspace</span>
        </div>
        <div className="workspace-account">
          <span className="workspace-account-email" title={user.email}>
            {user.email}
          </span>
          <span className="workspace-db-label">user_{user.id}.db</span>
          <span className="workspace-limit-summary">Max 200 rows · 2s limit</span>
          {user?.role === "admin" && (
            <Link className="section-switch-link" to="/admin">
              ← Admin Panel
            </Link>
          )}
          <button className="header-signout" onClick={onLogout} type="button">
            Sign out
          </button>
        </div>
      </header>

      {user.loginNotificationMessage && (
        <section
          aria-label="Login confirmation"
          aria-live="polite"
          className="notification-banner login-success-banner"
          role="status"
        >
          <strong>Login confirmation</strong>
          <p>
            {user.loginNotificationMessage}
            {user.emailNotificationDetail && (
              <small>{user.emailNotificationDetail}</small>
            )}
          </p>
        </section>
      )}

      <div className="workspace-body">
        <aside className="workspace-sidebar">
          <div className="workspace-sidebar-heading">
            <p className="eyebrow">USER SECTION</p>
            <h2 className="workspace-sidebar-title">Table explorer</h2>
          </div>
          <div className="sidebar-actions">
            <button
              className="sidebar-action"
              disabled={loadingTables}
              onClick={refreshTables}
              type="button"
            >
              {loadingTables ? "Refreshing..." : "Refresh"}
            </button>
            <button
              className="sidebar-action new-table-action"
              onClick={() => {
                setSelectedTable("");
                setSql(newTableQuery);
                setQueryResult(null);
                setExecutionTimeMs(null);
                setError("");
                editorRef.current?.focus();
              }}
              type="button"
            >
              + New table
            </button>
          </div>

          {tables.length ? (
            <ul className="table-list">
              {tables.map((table) => (
                <li key={table}>
                  <button
                    aria-current={selectedTable === table ? "true" : undefined}
                    className={selectedTable === table ? "active" : ""}
                    onClick={() => selectTable(table)}
                    type="button"
                  >
                    <TableIcon />
                    <span>{table}</span>
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="empty-tables">
              {loadingTables
                ? "Loading tables..."
                : "No tables yet. Create one to get started."}
            </p>
          )}

          <div className="quick-snippets">
            <h3>Quick snippets</h3>
            {snippets.map((snippet) => (
              <button
                key={snippet.label}
                onClick={() => {
                  setSelectedTable("");
                  setSql(snippet.sql);
                  setQueryResult(null);
                  setExecutionTimeMs(null);
                  setError("");
                  editorRef.current?.focus();
                }}
                type="button"
              >
                {snippet.label}
              </button>
            ))}
          </div>

          <div className="workspace-isolation-note">
            <DatabaseIcon />
            <p>
              Each account has its own SQLite database. Other users cannot
              access your workspace.
            </p>
          </div>
        </aside>

        <main className="workspace-editor">
          <div className={`workspace-main-panes${isEditorMaximized ? " editor-maximized" : ""}`}>
            <form className="sql-editor-form" onSubmit={runQuery}>
              <div className="sql-editor-card">
                <div className="sql-editor-toolbar">
                  <span className="sql-query-tab">SQL Query</span>
                  <div className="workspace-query-actions">
                    <button
                      aria-pressed={isEditorMaximized}
                      className="editor-tool-button"
                      onClick={() => setIsEditorMaximized((maximized) => !maximized)}
                      type="button"
                    >
                      {isEditorMaximized ? "Split View" : "Maximize Editor"}
                    </button>
                    <button
                      className="editor-tool-button"
                      disabled={isSubmitting}
                      onClick={() => {
                        setSql("");
                        setQueryResult(null);
                        setExecutionTimeMs(null);
                        setError("");
                        editorRef.current?.focus();
                      }}
                      type="button"
                    >
                      Clear
                    </button>
                    <button
                      className="run-query-button"
                      disabled={isSubmitting}
                      type="submit"
                    >
                      {isSubmitting ? "Running..." : "Run Query"}
                      <kbd>Ctrl / ⌘ + Enter</kbd>
                    </button>
                  </div>
                </div>
                <div className="sql-editor-body">
                  <div
                    aria-hidden="true"
                    className="sql-line-numbers"
                    ref={lineNumbersRef}
                  >
                    {sql.split("\n").map((_, index) => (
                      <span key={index}>{index + 1}</span>
                    ))}
                  </div>
                  <textarea
                    aria-label="SQL statement"
                    disabled={isSubmitting}
                    id="sql-statement"
                    onChange={(event) => setSql(event.target.value)}
                    onKeyDown={handleEditorKeyDown}
                    onScroll={syncLineNumbers}
                    ref={editorRef}
                    spellCheck="false"
                    value={sql}
                    wrap="off"
                  />
                </div>
              </div>
            </form>

            <section className="query-result-card" aria-live="polite">
              <div className="query-result-heading">
                <h2>Results</h2>
                {(queryResult || executionTimeMs !== null) && (
                  <span className="result-count">
                    {queryResult &&
                      `${queryResult.row_count} ${
                        queryResult.row_count === 1 ? "row" : "rows"
                      }`}
                    {executionTimeMs !== null &&
                      `${queryResult ? " · " : ""}${executionTimeMs.toFixed(0)} ms`}
                  </span>
                )}
              </div>
              {error ? (
                <div className="query-status query-status-error" role="alert">
                  <span className="query-status-indicator" />
                  <div>
                    <strong>Query failed</strong>
                    <p>{error}</p>
                  </div>
                </div>
              ) : queryResult ? (
                <>
                  <div className="query-status query-status-success" role="status">
                    <span className="query-status-indicator" />
                    <p>{queryResult.message}</p>
                  </div>
                  {queryResult.columns.length > 0 ? (
                    <div className="result-table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th scope="col">#</th>
                            {queryResult.columns.map((column, index) => (
                              <th key={`${column}-${index}`} scope="col">
                                {column}
                              </th>
                            ))}
                          </tr>
                        </thead>
                        <tbody>
                          {queryResult.rows.map((row, rowIndex) => (
                            <tr key={rowIndex}>
                              <td className="result-row-number">{rowIndex + 1}</td>
                              {row.map((value, columnIndex) => (
                                <td key={`${rowIndex}-${columnIndex}`}>
                                  {value === null ? (
                                    <span className="null-value-badge">NULL</span>
                                  ) : (
                                    formatCell(value)
                                  )}
                                </td>
                              ))}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  ) : (
                    <p className="no-result-rows">
                      This statement did not return any rows.
                    </p>
                  )}
                </>
              ) : (
                <div className="query-status query-status-empty">
                  <span className="query-status-indicator" />
                  <p>Run a statement to see results here.</p>
                </div>
              )}
            </section>
          </div>
        </main>
      </div>
    </div>
  );
}
