import { useState } from "react";
import { Link } from "react-router-dom";
import Feedback from "../components/Feedback.jsx";
import { postJson } from "../components/api.js";
import { sendAuthEmailNotification } from "../components/emailNotifier.js";

function PasswordToggleIcon({ visible }) {
  return (
    <svg aria-hidden="true" fill="none" viewBox="0 0 24 24">
      {visible ? (
        <>
          <path d="M3 3l18 18M10.6 10.7a2 2 0 002.7 2.7M9.9 4.2A10.8 10.8 0 0112 4c5.5 0 9 4.7 9.7 6.2.3.7.3 1.5 0 2.2a13 13 0 01-2.2 3M6.6 6.6A12.8 12.8 0 002.3 10.2a3.1 3.1 0 000 3.6C3.8 16.3 7.4 20 12 20c1.1 0 2.1-.2 3-.5" />
        </>
      ) : (
        <>
          <path d="M2.3 12.2a3.1 3.1 0 010-3.4C4.1 6.1 7.6 4 12 4s7.9 2.1 9.7 4.8a3.1 3.1 0 010 3.4C19.9 14.9 16.4 17 12 17s-7.9-2.1-9.7-4.8z" />
          <circle cx="12" cy="10.5" r="3" />
        </>
      )}
    </svg>
  );
}

export default function Register() {
  const [form, setForm] = useState({
    email: "",
    mobile: "",
    password: "",
    confirmPassword: "",
  });
  const [feedback, setFeedback] = useState({ type: "", message: "" });
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirmPassword, setShowConfirmPassword] = useState(false);
  const [submitted, setSubmitted] = useState(false);

  function updateField(event) {
    setForm({ ...form, [event.target.name]: event.target.value });
  }

  async function handleSubmit(event) {
    event.preventDefault();
    setSubmitted(true);
    setFeedback({ type: "", message: "" });

    const email = form.email.trim();
    const mobile = form.mobile.trim();
    if (!email || !mobile || !form.password || !form.confirmPassword) {
      setFeedback({ type: "error", message: "Please complete every field." });
      return;
    }
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
      setFeedback({ type: "error", message: "Enter a valid email address." });
      return;
    }
    if (!/^\d{10}$/.test(mobile)) {
      setFeedback({
        type: "error",
        message: "Mobile number must contain exactly 10 digits.",
      });
      return;
    }
    if (form.password.length < 8) {
      setFeedback({
        type: "error",
        message: "Password must be at least 8 characters long.",
      });
      return;
    }
    if (form.password !== form.confirmPassword) {
      setFeedback({ type: "error", message: "Passwords do not match." });
      return;
    }

    setIsSubmitting(true);
    try {
      await postJson("/register", {
        email,
        mobile,
        password: form.password,
      });
      const timestamp = new Date().toLocaleString();
      const emailNotification = sendAuthEmailNotification({
        toEmail: email,
        eventType: "Registration",
        timestamp,
      });
      const successMessage = `Registered successfully on ${timestamp}.`;
      setFeedback({
        type: "success",
        message: successMessage,
        detail: "Sending confirmation email...",
      });
      void emailNotification.then((status) => {
        setFeedback((current) =>
          current.type === "success" && current.message === successMessage
            ? { ...current, detail: status.detail }
            : current,
        );
      });
      setForm({ email: "", mobile: "", password: "", confirmPassword: "" });
    } catch (error) {
      setFeedback({ type: "error", message: error.message });
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <div className="form-card">
      <p className="eyebrow">GET STARTED</p>
      <h2>Create your account</h2>
      <p className="form-intro">Enter your details to register.</p>
      <Feedback {...feedback} />
      <form onSubmit={handleSubmit} noValidate>
        <label htmlFor="email">Email address</label>
        <input
          aria-invalid={Boolean(submitted && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(form.email.trim()))}
          autoComplete="email"
          id="email"
          name="email"
          onChange={updateField}
          placeholder="you@example.com"
          type="email"
          value={form.email}
        />
        <label htmlFor="mobile">Mobile number</label>
        <input
          aria-invalid={Boolean(submitted && !/^\d{10}$/.test(form.mobile.trim()))}
          autoComplete="tel"
          id="mobile"
          inputMode="numeric"
          maxLength={10}
          name="mobile"
          onChange={updateField}
          placeholder="10-digit number; country code added automatically"
          type="tel"
          value={form.mobile}
        />
        <label htmlFor="password">Password</label>
        <div className="password-field">
          <input
            aria-invalid={Boolean(submitted && form.password.length < 8)}
            autoComplete="new-password"
            id="password"
            name="password"
            onChange={updateField}
            placeholder="At least 8 characters"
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
            <PasswordToggleIcon visible={showPassword} />
          </button>
        </div>
        <label htmlFor="confirmPassword">Confirm password</label>
        <div className="password-field">
          <input
            aria-invalid={Boolean(submitted && form.password !== form.confirmPassword)}
            autoComplete="new-password"
            id="confirmPassword"
            name="confirmPassword"
            onChange={updateField}
            placeholder="Enter your password again"
            type={showConfirmPassword ? "text" : "password"}
            value={form.confirmPassword}
          />
          <button
            aria-label={showConfirmPassword ? "Hide confirmation" : "Show confirmation"}
            className="password-toggle"
            disabled={isSubmitting}
            onClick={() => setShowConfirmPassword((visible) => !visible)}
            type="button"
          >
            <PasswordToggleIcon visible={showConfirmPassword} />
          </button>
        </div>
        <button className="primary-button" disabled={isSubmitting} type="submit">
          {isSubmitting ? "Creating account..." : "Create account"}
        </button>
      </form>
      <p className="form-footer">
        Already have an account? <Link to="/login">Sign in</Link>
      </p>
    </div>
  );
}
