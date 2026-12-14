import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import Feedback from "../components/Feedback.jsx";
import { postJson } from "../components/api.js";
import { sendAuthEmailNotification } from "../components/emailNotifier.js";

export default function Login({ onLogin }) {
  const [form, setForm] = useState({ identifier: "", password: "" });
  const [feedback, setFeedback] = useState({ type: "", message: "" });
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [submitted, setSubmitted] = useState(false);
  const navigate = useNavigate();
  const location = useLocation();

  useEffect(() => {
    if (location.state?.sessionExpired) {
      setFeedback({
        type: "error",
        message: "Session expired. Please sign in again.",
      });
      navigate("/login", { replace: true, state: null });
    }
  }, [location.state, navigate]);

  function updateField(event) {
    setForm({ ...form, [event.target.name]: event.target.value });
  }

  async function handleSubmit(event) {
    event.preventDefault();
    setSubmitted(true);
    setFeedback({ type: "", message: "" });
    const identifier = form.identifier.trim();
    if (!identifier || !form.password.trim()) {
      setFeedback({ type: "error", message: "Please enter both fields." });
      return;
    }
    setIsSubmitting(true);
    try {
      const result = await postJson("/login", {
        identifier,
        password: form.password,
      });
      const timestamp = new Date().toLocaleString();
      const loginNotificationMessage = `Logged in successfully on ${timestamp}.`;
      const emailNotification = sendAuthEmailNotification({
        toEmail: result.email,
        eventType: "Login",
        timestamp,
      });
      onLogin({
        ...result,
        loginNotificationMessage,
        emailNotificationDetail: "Sending confirmation email...",
      });
      void emailNotification.then((status) => {
        onLogin((currentSession) =>
          currentSession?.access_token === result.access_token
            ? { ...currentSession, emailNotificationDetail: status.detail }
            : currentSession,
        );
      });
      navigate(
        result.role === "admin"
          ? "/admin"
          : result.role === "user"
            ? "/workspace"
            : "/login",
        { replace: true },
      );
    } catch (error) {
      setFeedback({ type: "error", message: error.message });
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <div className="form-card">
      <p className="eyebrow">WELCOME BACK</p>
      <h2>Database Login</h2>
      <p className="form-intro">Use your authorized account credentials to continue.</p>
      <Feedback {...feedback} />
      <form onSubmit={handleSubmit} noValidate>
        <label htmlFor="identifier">Email or mobile number</label>
        <input
          aria-invalid={submitted && !form.identifier.trim()}
          autoComplete="username"
          id="identifier"
          name="identifier"
          onChange={updateField}
          placeholder="you@example.com or 10-digit mobile"
          type="text"
          value={form.identifier}
        />
        <div className="password-label-row">
          <label htmlFor="password">Password</label>
        </div>
        <div className="password-field">
          <input
            aria-invalid={submitted && !form.password}
            autoComplete="current-password"
            id="password"
            name="password"
            onChange={updateField}
            placeholder="Enter your password"
            type={showPassword ? "text" : "password"}
            value={form.password}
          />
          <button
            aria-label={showPassword ? "Hide password" : "Show password"}
            className="password-toggle"
            disabled={isSubmitting}
            onClick={() => setShowPassword((visible) => !visible)}
            type="button"
          >
            {showPassword ? (
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="M3 3l18 18M10.6 10.7a2 2 0 002.7 2.7M9.9 4.2A10.8 10.8 0 0112 4c5.5 0 9 4.7 9.7 6.2.3.7.3 1.5 0 2.2a13 13 0 01-2.2 3M6.6 6.6A12.8 12.8 0 002.3 10.2a3.1 3.1 0 000 3.6C3.8 16.3 7.4 20 12 20c1.1 0 2.1-.2 3-.5" />
              </svg>
            ) : (
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="M2.3 12.2a3.1 3.1 0 010-3.4C4.1 6.1 7.6 4 12 4s7.9 2.1 9.7 4.8a3.1 3.1 0 010 3.4C19.9 14.9 16.4 17 12 17s-7.9-2.1-9.7-4.8z" />
                <circle cx="12" cy="10.5" r="3" />
              </svg>
            )}
          </button>
        </div>
        <button className="primary-button" disabled={isSubmitting} type="submit">
          {isSubmitting ? "Signing in..." : "Sign in"}
        </button>
      </form>
      <p className="form-footer">
        Don&apos;t have an account? <Link to="/register">Create one</Link>
      </p>
    </div>
  );
}
